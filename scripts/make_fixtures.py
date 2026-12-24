"""Copy chosen official records into tests/fixtures, unchanged except for blanked private fields.

VIN fragments, dealer contacts and operator names are blanked because the repo may be public.
Run once after `precursor ingest`; the output is committed.
"""

import gzip
import zipfile

import yaml

from precursor.adapters.bulletins import PERIODS, source_name
from precursor.adapters.nhtsa import SOURCES, ReadReport, SnapshotRegistry, read_lines
from precursor.config import ROOT, load_config

PRIVATE = ("vin", "dealer_name", "dealer_tel", "dealer_city", "dealer_zip", "vehicle_operator")
COMPLAINTS = {
    # Jeep key-contact reports, in the order they became public
    "10101116", "10103300", "10106060", "10116788", "10128091", "10128093", "10130780",
    "10131310", "10145501", "10146213", "10153018", "10162933", "10171313", "10192237", "10231011",
    # GM ignition reports, including the only one that joins a shut-off to an airbag failure
    "10039325", "10129121", "10134151", "10145959", "10168551", "10169851",
    "10480814",  # says the knee did NOT hit the keys
    "10299188",  # power steering loss, not a stall
    "10277637",  # text added later, with the UPDATED marker after the new words
    "10197022",  # listed in a House report on ignition switches, but about a turn signal
    "10100533",  # "UPDATED, TSB 04-02-35" is a bulletin number, not a date
    "10545302",  # update marker dated 2103
    "10074060",  # added to the file before its received date
    "10074380",  # failure date 1901
    "6900627", "539055",  # one number covering two vehicles, before the 2002 change
}  # fmt: skip
ACTIONS = {"PE14017"}
BULLETINS = (b"WTY031", b"SC330", b"TSB-ELE-104")
ANSWER_KEY = yaml.safe_load((ROOT / "refs" / "recall_matches.yaml").read_text())
CAMPAIGNS = {
    campaign
    for key, entry in ANSWER_KEY.items()
    if key != "version"
    for campaign in (*entry["matches"], *entry["rejected"])
}
WANTED = {"cmpl": ("odino", COMPLAINTS), "inv": ("nhtsa_action_number", ACTIONS)}


def main() -> None:
    config = load_config()
    registry = SnapshotRegistry(config)
    for source in SOURCES:
        name, wanted = WANTED.get(source.name, ("campno", CAMPAIGNS))
        index = source.fields.index(name)
        private = {source.fields.index(f) for f in PRIVATE if f in source.fields}
        archive = registry.store.path(registry.latest_ok(source.name).sha256)
        kept: list[bytes] = []
        for _, line in read_lines(archive, len(source.fields), ReadReport()):
            cells = line.split(b"\t")
            if not line.strip():
                kept.append(line)  # keep the blank lines so the reader has to handle them
            elif len(cells) == len(source.fields) and cells[index].decode() in wanted:
                kept.append(b"\t".join(b"" if i in private else c for i, c in enumerate(cells)))
        target = ROOT / "tests" / "fixtures" / f"{source.name}.tsv.gz"
        target.write_bytes(gzip.compress(b"\r\n".join(kept) + b"\r\n", mtime=0))
        print(source.name, len(kept), target.stat().st_size)
    _bulletins(registry)


def _bulletins(registry: SnapshotRegistry) -> None:
    """The Sorento headlight notices, one unrelated notice, and each notice's repeated rows."""
    kept = []
    for period in PERIODS:
        with zipfile.ZipFile(
            registry.store.path(registry.latest_ok(source_name(period)).sha256)
        ) as z:
            for line in z.open(z.namelist()[0]):
                cells = line.rstrip(b"\r\n").split(b"\t")
                if (
                    cells[7:9] == [b"KIA", b"SORENTO"]
                    and cells[9] in (b"2016", b"2017", b"2018")
                    and cells[3].startswith(BULLETINS)
                ):
                    kept.append(line)
    target = ROOT / "tests" / "fixtures" / "bulletins.tsv.gz"
    target.write_bytes(gzip.compress(b"".join(kept), mtime=0))
    print("bulletins", len(kept), target.stat().st_size)


if __name__ == "__main__":
    main()
