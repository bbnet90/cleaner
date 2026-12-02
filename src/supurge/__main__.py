"""Giriş noktası. Arayüz 5. aşamada eklenecek, şimdilik yalnızca `report` komutu var."""

from __future__ import annotations

import argparse
import sys

from . import __version__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="supurge", description="Güvenli, kural tabanlı disk temizleme aracı")
    parser.add_argument("--version", action="version", version=f"Süpürge {__version__}")
    sub = parser.add_subparsers(dest="cmd")
    rp = sub.add_parser("report", help="hiçbir şey silmeden rapor üretir")
    rp.add_argument("--all", action="store_true", help="varsayılan kapalı kuralları da seçili göster")
    rp.add_argument("--max-items", type=int, default=10, help="kural başına gösterilecek öğe sayısı")
    rp.add_argument("--age", action="append", default=[], metavar="KURAL=YAŞ",
                    help="yaş seçimi, örn. tmp=1w (1w, 1m, 3m)")
    rp.add_argument("--rules", help="kullanıcı kural dosyası yolu")
    args = parser.parse_args(argv)

    if args.cmd == "report":
        from .app.cli import run_report
        return run_report(args.all, args.max_items, args.age, args.rules)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
