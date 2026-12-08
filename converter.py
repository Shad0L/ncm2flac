"""Extract local NCM audio and optionally transcode it to FLAC or MP3."""

import base64
import json
import os
import re
import ssl
import struct
import subprocess
from dataclasses import dataclass
from http.client import HTTPException
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from urllib.parse import urlsplit, urlunsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

import certifi
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from Crypto.Util.strxor import strxor
from imageio_ffmpeg import get_ffmpeg_exe
from mutagen import MutagenError
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, TALB, TIT2, TPE1, PictureType
from mutagen.mp3 import MP3


NCM_SIGNATURE = b"CTENFDAM"
CORE_KEY = b"hzHRAmso5kInbaxW"
METADATA_KEY = bytes.fromhex("2331346c6a6b5f215c5d2630553c2728")
KEY_PREFIX = b"neteasecloudmusic"
METADATA_PREFIX = b"163 key(Don't modify):"
CHUNK_SIZE = 1024 * 1024  # A multiple of the 256-byte audio mask period.
MAX_COVER_SIZE = (1 << 24) - 128  # Leave space for the FLAC picture header.
MUSIC_TAGS = {"title": TIT2, "artist": TPE1, "album": TALB}
NETEASE_IMAGE_HOST = re.compile(r"p[0-9]+\.music\.126\.net")


class ConversionError(Exception):
    """A conversion error that can be shown in the UI."""


@dataclass(frozen=True)
class NCMMetadata:
    tags: dict[str, list[str]]
    cover_url: str = ""


@dataclass(frozen=True)
class ConversionResult:
    path: Path
    tags: dict[str, list[str]]
    cover_status: str


def _read_exact(file: BinaryIO, size: int) -> bytes:
    data = file.read(size)
    if len(data) != size:
        raise ConversionError("NCM 文件不完整，无法读取音频数据。")
    return data


def _uint32(file: BinaryIO) -> int:
    return struct.unpack("<I", _read_exact(file, 4))[0]


def _undo_xor(data: bytes, mask: int) -> bytes:
    return data.translate(bytes(value ^ mask for value in range(256)))


def _decrypt_block(data: bytes, key: bytes) -> bytes:
    return unpad(AES.new(key, AES.MODE_ECB).decrypt(data), AES.block_size)


def _audio_mask(key: bytes) -> bytes:
    box = list(range(256))
    position = 0
    for index in range(256):
        position = (position + box[index] + key[index % len(key)]) & 0xFF
        box[index], box[position] = box[position], box[index]

    mask = bytearray()
    for index in range(256):
        next_index = (index + 1) & 0xFF
        value = box[next_index]
        mask.append(box[(value + box[(value + next_index) & 0xFF]) & 0xFF])
    return bytes(mask)


def _tag_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8").strip()


def _decode_metadata(data: bytes) -> NCMMetadata:
    data = _undo_xor(data, 0x63)
    if not data.startswith(METADATA_PREFIX):
        return NCMMetadata({})
    try:
        encoded = b"".join(data[len(METADATA_PREFIX):].split())
        encrypted = base64.b64decode(encoded + b"=" * (-len(encoded) % 4), validate=True)
        payload = _decrypt_block(encrypted, METADATA_KEY)
        prefix, _, json_data = payload.partition(b":")
        if prefix not in (b"music", b"dj"):
            return NCMMetadata({})
        fields = json.loads(json_data)
    except (ValueError, RecursionError):
        return NCMMetadata({})
    if not isinstance(fields, dict):
        return NCMMetadata({})

    envelope = fields
    if prefix == b"dj" and isinstance(envelope.get("mainMusic"), dict):
        fields = envelope["mainMusic"]

    title = _tag_text(fields.get("musicName")) or _tag_text(fields.get("name"))
    album = fields.get("album") or fields.get("al")
    album_name = _tag_text(album.get("name") if isinstance(album, dict) else album)
    cover_url = _tag_text(fields.get("albumPic"))
    if isinstance(album, dict):
        cover_url = cover_url or _tag_text(album.get("picUrl"))
    cover_url = cover_url or _tag_text(envelope.get("albumPic"))

    artists = fields.get("artist") or fields.get("artists") or fields.get("ar")
    if isinstance(artists, str):
        artists = [artists]
    names = []
    if isinstance(artists, list):
        for artist in artists:
            if isinstance(artist, list) and artist:
                artist = artist[0]
            elif isinstance(artist, dict):
                artist = artist.get("name")
            if name := _tag_text(artist):
                names.append(name)
    tags = {name: values for name, values in (("title", [title]), ("album", [album_name]),
                                               ("artist", names)) if any(values)}
    return NCMMetadata(tags, cover_url)


def _cover_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return ""


def _netease_cover_url(value: str) -> str:
    try:
        parts = urlsplit(value if not value.startswith("//") else "https:" + value)
        if (parts.scheme in ("http", "https") and parts.hostname
                and NETEASE_IMAGE_HOST.fullmatch(parts.hostname)
                and not parts.username and parts.password is None
                and parts.port in (None, 80, 443) and parts.path.startswith("/")):
            return urlunsplit(("https", parts.hostname, parts.path, parts.query, ""))
    except ValueError:
        pass
    return ""


class _CoverRedirectHandler(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if url := _netease_cover_url(newurl):
            return super().redirect_request(req, fp, code, msg, headers, url)
        return None


def _download_cover(url: str) -> bytes:
    try:
        context = ssl.create_default_context(cafile=certifi.where())
        opener = build_opener(HTTPSHandler(context=context), _CoverRedirectHandler())
        request = Request(url, headers={"Accept": "image/jpeg, image/png", "User-Agent": "NCMConverter/1.1"})
        with opener.open(request, timeout=5) as response:
            data = response.read(MAX_COVER_SIZE + 1)
    except (OSError, HTTPException, ValueError):
        return b""
    return data if len(data) <= MAX_COVER_SIZE and _cover_type(data) else b""


def _extract(source: Path, destination: Path) -> tuple[str, NCMMetadata, bytes]:
    with source.open("rb") as file:
        if file.read(8) != NCM_SIGNATURE:
            raise ConversionError("文件头不符合网易云音乐的 NCM 格式。")
        _read_exact(file, 2)  # Reserved bytes.
        key_size = _uint32(file)
        if not 16 <= key_size <= 65536 or key_size % AES.block_size:
            raise ConversionError("NCM 音频密钥长度无效。")
        key_data = _read_exact(file, key_size)
        try:
            key = _decrypt_block(_undo_xor(key_data, 0x64), CORE_KEY)
        except ValueError as error:
            raise ConversionError("无法读取 NCM 音频密钥。") from error
        if not key.startswith(KEY_PREFIX) or len(key) <= len(KEY_PREFIX):
            raise ConversionError("NCM 音频密钥无效。")

        size = os.fstat(file.fileno()).st_size
        metadata_size = _uint32(file)
        if file.tell() + metadata_size + 13 > size:
            raise ConversionError("NCM 元数据区域不完整。")
        metadata = NCMMetadata({})
        if metadata_size <= CHUNK_SIZE:
            metadata = _decode_metadata(_read_exact(file, metadata_size))
        else:
            file.seek(metadata_size, os.SEEK_CUR)

        _read_exact(file, 5)  # CRC32 and cover version.
        frame_size = _uint32(file)
        cover_size = _uint32(file)
        frame_size = frame_size or cover_size
        if cover_size > frame_size or file.tell() + frame_size >= size:
            raise ConversionError("NCM 封面区域无效或缺少音频数据。")
        audio_offset = file.tell() + frame_size
        cover = _read_exact(file, cover_size) if cover_size <= MAX_COVER_SIZE else b""
        file.seek(audio_offset)

        mask = _audio_mask(key[len(KEY_PREFIX):]) * (CHUNK_SIZE // 256)
        first = file.read(CHUNK_SIZE)
        decoded = strxor(first, mask[:len(first)])
        if decoded.startswith(b"fLaC"):
            extension = "flac"
        elif decoded.startswith(b"ID3") or (
            len(decoded) >= 2 and decoded[0] == 0xFF and decoded[1] & 0xE0 == 0xE0
        ):
            extension = "mp3"
        else:
            raise ConversionError("无法识别 NCM 中的音频，仅支持内含 FLAC 或 MP3 的文件。")

        with destination.open("wb") as output:
            output.write(decoded)
            while chunk := file.read(CHUNK_SIZE):
                output.write(strxor(chunk, mask[:len(chunk)]))

    return extension, metadata, cover if _cover_type(cover) else b""


def _load_audio(path: Path, extension: str) -> FLAC | MP3:
    try:
        audio = FLAC(path) if extension == "flac" else MP3(path)
        if audio.info.length <= 0:
            raise ConversionError("音频数据为空或已损坏。")
        return audio
    except MutagenError as error:
        raise ConversionError(f"无法读取 {extension.upper()} 音频数据。") from error


def _transcode(source: Path, destination: Path, channels: int) -> None:
    try:
        ffmpeg = get_ffmpeg_exe()
    except RuntimeError as error:
        raise ConversionError("找不到 FFmpeg，请重新安装 imageio-ffmpeg 或配置 IMAGEIO_FFMPEG_EXE。") from error

    if destination.suffix == ".flac":
        options = ["-c:a", "flac"]
    else:
        options = ["-c:a", "libmp3lame", "-q:a", "2", "-id3v2_version", "3"]
        if channels > 2:
            options.extend(["-ac", "2"])

    try:
        subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
             "-i", str(source), "-map", "0:a:0", "-map_metadata", "0", *options,
             str(destination)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip()
        raise ConversionError(f"FFmpeg 转码失败。\n{detail}".strip()) from error
    except OSError as error:
        raise ConversionError(f"无法启动 FFmpeg：{error}") from error


def _embedded_cover(audio: FLAC | MP3, *, front_only: bool = False) -> bytes:
    if isinstance(audio, FLAC):
        pictures = audio.pictures
    else:
        pictures = audio.tags.getall("APIC") if audio.tags else []
    for picture in sorted(pictures, key=lambda picture: picture.type != PictureType.COVER_FRONT):
        if front_only and picture.type != PictureType.COVER_FRONT:
            break
        if len(picture.data) <= MAX_COVER_SIZE and _cover_type(picture.data):
            return picture.data
    return b""


def _music_tags(audio: FLAC | MP3) -> dict[str, list[str]]:
    tags = {}
    for name, frame_class in MUSIC_TAGS.items():
        if isinstance(audio, FLAC):
            values = audio.get(name, [])
        else:
            frame = audio.tags.get(frame_class.__name__) if audio.tags else None
            values = frame.text if frame else []
        if values:
            tags[name] = list(values)
    return tags


def _write_tags(audio: FLAC | MP3, tags: dict[str, list[str]], cover: bytes) -> None:
    if cover and _embedded_cover(audio, front_only=True):
        cover = b""
    if not tags and not cover:
        return
    mp3_version = 4 if isinstance(audio, MP3) and audio.tags and audio.tags.version >= (2, 4) else 3
    if audio.tags is None:
        audio.add_tags()
    try:
        if isinstance(audio, FLAC):
            for name, values in tags.items():
                audio[name] = values
            if cover:
                other_pictures = [p for p in audio.pictures if p.type != PictureType.COVER_FRONT]
                audio.clear_pictures()
                for picture in other_pictures:
                    audio.add_picture(picture)
                picture = Picture()
                picture.type = PictureType.COVER_FRONT
                picture.mime = _cover_type(cover)
                picture.data = cover
                audio.add_picture(picture)
            audio.save()
        else:
            for name, frame_class in MUSIC_TAGS.items():
                if name in tags:
                    audio.tags.add(frame_class(encoding=3, text=tags[name]))
            if cover:
                for picture in audio.tags.getall("APIC"):
                    if picture.type == PictureType.COVER_FRONT:
                        del audio.tags[picture.HashKey]
                description = "Cover"
                while f"APIC:{description}" in audio.tags:
                    description += " "
                audio.tags.add(APIC(encoding=3, mime=_cover_type(cover),
                                    type=PictureType.COVER_FRONT, desc=description, data=cover))
            if mp3_version == 3:
                audio.tags.update_to_v23()
            audio.save(v2_version=mp3_version, v23_sep=" / ")
    except (MutagenError, ValueError) as error:
        raise ConversionError("无法保存歌曲标签或封面。") from error


def _publish(staged: Path, directory: Path, stem: str, extension: str) -> Path:
    # Reserve the final name exclusively, then replace our reservation on the same volume.
    for index in count(1):
        suffix = "" if index == 1 else f" ({index})"
        destination = directory / f"{stem}{suffix}.{extension}"
        try:
            with destination.open("xb"):
                pass
        except FileExistsError:
            continue
        try:
            staged.replace(destination)
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        return destination


def convert_with_details(source: Path, output_dir: Path | None = None, target: str = "original",
                         *, download_cover: bool = False) -> ConversionResult:
    """Convert one file and report which song information was written."""
    if target not in ("original", "flac", "mp3"):
        raise ValueError(f"Unsupported output format: {target}")
    source = source.absolute()
    directory = output_dir.absolute() if output_dir is not None else source.parent
    with TemporaryDirectory(prefix=".ncm-convert-", dir=directory) as temporary:
        workspace = Path(temporary)
        extracted = workspace / "source.audio"
        extension, metadata, cover = _extract(source, extracted)
        audio = _load_audio(extracted, extension)
        cover = _embedded_cover(audio, front_only=True) or cover or _embedded_cover(audio)
        cover_status = "已写入（源文件内嵌）" if cover else "未写入（源文件没有可用封面）"
        if not cover and metadata.cover_url:
            if not download_cover:
                cover_status = "未写入（已关闭联网获取）"
            elif url := _netease_cover_url(metadata.cover_url):
                cover = _download_cover(url)
                cover_status = "已写入（网易云音乐）" if cover else "未写入（网易云封面获取失败）"
            else:
                cover_status = "未写入（封面地址不可用）"
        tags = metadata.tags
        if target == "original" or target == extension:
            staged = extracted
        else:
            tags = _music_tags(audio) | tags
            staged = workspace / f"export.{target}"
            _transcode(extracted, staged, audio.info.channels)
            extension = target
            audio = _load_audio(staged, extension)
        _write_tags(audio, tags, cover)
        saved_tags = _music_tags(audio)
        path = _publish(staged, directory, source.stem, extension)
        return ConversionResult(path, saved_tags, cover_status)


def convert(source: Path, output_dir: Path | None = None, target: str = "original",
            *, download_cover: bool = False) -> Path:
    """Convert one file and return the path of the completed export."""
    return convert_with_details(source, output_dir, target, download_cover=download_cover).path
