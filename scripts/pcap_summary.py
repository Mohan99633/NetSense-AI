"""Summarize frame metadata from an operator-provided classic PCAP, offline."""

import argparse
import json
from pathlib import Path
from struct import unpack

MAGIC = {
    b"\xd4\xc3\xb2\xa1": "<",
    b"\xa1\xb2\xc3\xd4": ">",
    b"\x4d\x3c\xb2\xa1": "<",
    b"\xa1\xb2\x3c\x4d": ">",
}


def summarize(path: Path) -> dict:
    from scapy.utils import RawPcapReader

    if not path.is_file() or path.stat().st_size > 256 * 1024**2:
        raise ValueError("Select a regular capture file of at most 256 MiB")
    # Validate record lengths before using the optional decoder.
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24 or header[:4] not in MAGIC:
            raise ValueError("A classic uncompressed PCAP file is required")
        order = MAGIC[header[:4]]
        end = path.stat().st_size
        while stream.tell() < end:
            record = stream.read(16)
            if len(record) != 16:
                raise ValueError("Truncated frame header")
            captured, wire = unpack(order + "II", record[8:])
            if captured > min(wire, 262144, end - stream.tell()):
                raise ValueError("Invalid captured frame length")
            stream.seek(captured, 1)
    frames = octets = truncated = 0
    with RawPcapReader(str(path)) as reader:
        for _, metadata in reader:
            frames += 1
            octets += metadata.wirelen
            truncated += metadata.caplen < metadata.wirelen
        return {
            "source": "historical",
            "link_type": reader.linktype,
            "frames": frames,
            "wire_bytes": octets,
            "truncated_frames": truncated,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    try:
        print(json.dumps(summarize(parser.parse_args().file), indent=2))
    except (ImportError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
