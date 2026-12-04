"""Omnisphereのパッチを、画面を開かずに探して .aupreset にする。

Omnisphereのパッチ集（`Settings Library/Patches/Factory/*.db`）は、先頭にXMLの目次
（`<FileSystem>` … `</FileSystem>`）、その後ろにパッチのファイル（.prt_omn・中身はXML）が連結されている。
目次の offset は `</FileSystem>` の後ろの改行を飛ばした位置が0。

Omnisphereの状態（aurender の --save / aushow で保存した .aupreset）は8パートのマルチで、
各パートに `<SynthEngine >…</SynthEngine>` がパッチの中身ごと入っている。パッチのファイルも同じ
`<SynthEngine >` の塊を持つので、状態のパート1の塊をパッチの塊に差し替えれば、そのパッチを読んだ状態になる
（音の素材は名前で参照していて、読み込み時にSTEAMから引かれる）。

使い方:
  omni_patch.py list   [--lib 名前]                  # パッチ集ごとの分類と数
  omni_patch.py search <正規表現> [--lib 名前] [--dir 分類]   # 名前・説明文・属性で探す
  omni_patch.py make   <パッチ集> <パッチ名> <基にする状態.aupreset> <出力.aupreset>

  例: omni_patch.py search "round|warm" --dir "Synth Bass"
      omni_patch.py make "Hardware Library" "SH01A - Classic 101" omnisphere-default.aupreset classic101.aupreset
      aurender render Ambr GOSW notes.json out.wav --load classic101.aupreset --wait 20

罠: Omnisphereのベースは、書いた音より1〜2オクターブ下で鳴るパッチが多い（Hardware Libraryのベースは
2オクターブ下が多かった）。20Hz未満まで見て一番強い山を測り、移調してから使う（labs 2026-12-04）。
"""
import argparse
import html
import plistlib
import re
import sys
from pathlib import Path

FACTORY = Path.home() / "Library/Application Support/Spectrasonics/STEAM/Omnisphere/Settings Library/Patches/Factory"
ENGINE = re.compile(r"<SynthEngine >.*?</SynthEngine>", re.S)


def load(path: Path):
    raw = path.read_bytes()
    end = raw.index(b"</FileSystem>") + len(b"</FileSystem>")
    base = end
    while raw[base:base + 1] in (b"\n", b"\r"):
        base += 1
    entries, stack = [], []
    for m in re.finditer(r'<DIR name="([^"]*)">|</DIR>|<FILE name="([^"]*)" offset="(\d+)" size="(\d+)"/>',
                         raw[:end].decode("utf-8")):
        if m.group(1) is not None:
            stack.append(html.unescape(m.group(1)))
        elif m.group(0) == "</DIR>":
            stack.pop()
        else:
            entries.append(("/".join(stack), html.unescape(m.group(2)), int(m.group(3)), int(m.group(4))))
    return raw, base, entries


def patches(lib: str | None):
    libs = [FACTORY / f"{lib}.db"] if lib else sorted(FACTORY.glob("*.db"))
    for db in libs:
        raw, base, ents = load(db)
        for d, name, off, size in ents:
            if name.endswith(".prt_omn"):
                yield db.stem, d, name[:-8], raw[base + off: base + off + size]


def attrs(body: bytes) -> dict[str, list[str]]:
    m = re.search(rb'<ENTRYDESCR\s+name="[^"]*"\s+library="[^"]*"\s+ATTRIB_VALUE_DATA="([^"]*)"', body)
    out: dict[str, list[str]] = {}
    if m:
        # 値の中の「;」は &#59; でなく生で入ることがあるので、既知のキーの前でだけ切る
        text = html.unescape(m.group(1).decode("utf-8", "replace"))
        for k, v in re.findall(r"(?:^|;)([A-Za-z ]+)=(.*?)(?=;[A-Za-z ]+=|;?$)", text):
            out.setdefault(k, []).append(v)
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("--lib")
    p = sub.add_parser("search"); p.add_argument("pattern"); p.add_argument("--lib"); p.add_argument("--dir")
    p = sub.add_parser("make")
    for k in ("lib", "name", "base", "out"):
        p.add_argument(k)
    a = ap.parse_args()

    if a.cmd == "list":
        count: dict[tuple[str, str], int] = {}
        for lib, d, _, _ in patches(a.lib):
            key = (lib, d.split("/")[0])
            count[key] = count.get(key, 0) + 1
        for (lib, top), n in sorted(count.items()):
            print(f"{lib}\t{top}\t{n}")
    elif a.cmd == "search":
        rx = re.compile(a.pattern, re.I)
        for lib, d, name, body in patches(a.lib):
            if a.dir and not d.startswith(a.dir):
                continue
            at = attrs(body)
            blob = " ".join([name] + [v for vs in at.values() for v in vs])
            if rx.search(blob):
                desc = " ".join(at.get("Description", []))[:120]
                print(f"{lib}\t{d}\t{name}\tType={','.join(at.get('Type', []))}\t{desc}")
    else:
        hit = [b for lib, _, name, b in patches(a.lib) if name == a.name]
        if len(hit) != 1:
            sys.exit(f"{a.lib} / {a.name}: {len(hit)} 件")
        eng = ENGINE.search(hit[0].decode("utf-8"))
        pl = plistlib.load(open(a.base, "rb"))
        state = pl["data0"].rstrip(b"\0").decode("utf-8")
        first = ENGINE.search(state)
        if not eng or not first:
            sys.exit("SynthEngine の塊が見つからない")
        pl["data0"] = (state[:first.start()] + eng.group(0) + state[first.end():]).encode("utf-8") + b"\0"
        pl["name"] = a.name
        with open(a.out, "wb") as f:
            plistlib.dump(pl, f, fmt=plistlib.FMT_XML)
        print("wrote", a.out)


if __name__ == "__main__":
    main()
