"""Omnisphere・Keyscapeのパッチを、画面を開かずに探して .aupreset にする。

パッチ集（`Settings Library/Patches/Factory/*.db`）は、先頭にXMLの目次
（`<FileSystem>` … `</FileSystem>`）、その後ろにパッチのファイル（.prt_omn・中身はXML）が連結されている。
目次の offset は `</FileSystem>` の後ろの改行を飛ばした位置が0。

Omnisphereの状態（aurender の --save / aushow で保存した .aupreset）は8パートのマルチで、
各パートに `<SynthEngine >…</SynthEngine>` がパッチの中身ごと入っている。パッチのファイルも同じ
`<SynthEngine >` の塊を持つので、状態のパート1の塊をパッチの塊に差し替えれば、そのパッチを読んだ状態になる
（音の素材は名前で参照していて、読み込み時にSTEAMから引かれる）。

Keyscapeも同じ形（パッチは .prt_key、状態は8パートの `<SynthEngine >`）なので、`--plugin keyscape` で同じ手が使える
（2026-12-05。基にする状態は、Keyscapeで一度音色を読んで保存したもの。既定の状態は無音）。

使い方（どれも --plugin keyscape でKeyscapeのパッチ集を見る。既定は omnisphere）:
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
from pathlib import Path

STEAM = Path.home() / "Library/Application Support/Spectrasonics/STEAM"
# プラグインごとの (パッチ集の置き場, パッチの拡張子)
PLUGINS = {
    "omnisphere": (STEAM / "Omnisphere/Settings Library/Patches/Factory", ".prt_omn"),
    "keyscape": (STEAM / "Keyscape/Settings Library/Patches/Factory", ".prt_key"),
}
FACTORY = PLUGINS["omnisphere"][0]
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


def patches(lib: str | None, plugin: str = "omnisphere"):
    factory, ext = PLUGINS[plugin]
    libs = [factory / f"{lib}.db"] if lib else sorted(factory.glob("*.db"))
    for db in libs:
        raw, base, ents = load(db)
        for d, name, off, size in ents:
            if name.endswith(ext):
                yield db.stem, d, name[: -len(ext)], raw[base + off: base + off + size]


def make_state(plugin: str, lib: str, name: str, base_state: Path, out: Path) -> None:
    """基にする状態のパート1を、パッチの `<SynthEngine >` の塊に差し替えて .aupreset に書く。"""
    hit = [b for _, _, n, b in patches(lib, plugin) if n == name]
    if len(hit) != 1:
        raise SystemExit(f"{plugin} / {lib} / {name}: {len(hit)} 件")
    eng = ENGINE.search(hit[0].decode("utf-8"))
    with open(base_state, "rb") as f:
        pl = plistlib.load(f)
    state = pl["data0"].rstrip(b"\0").decode("utf-8")
    first = ENGINE.search(state)
    if not eng or not first:
        raise SystemExit("SynthEngine の塊が見つからない")
    pl["data0"] = (state[:first.start()] + eng.group(0) + state[first.end():]).encode("utf-8") + b"\0"
    pl["name"] = name
    with open(out, "wb") as f:
        plistlib.dump(pl, f, fmt=plistlib.FMT_XML)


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
    ap.add_argument("--plugin", choices=sorted(PLUGINS), default="omnisphere")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("--lib")
    p = sub.add_parser("search"); p.add_argument("pattern"); p.add_argument("--lib"); p.add_argument("--dir")
    p = sub.add_parser("make")
    for k in ("lib", "name", "base", "out"):
        p.add_argument(k)
    a = ap.parse_args()

    if a.cmd == "list":
        count: dict[tuple[str, str], int] = {}
        for lib, d, _, _ in patches(a.lib, a.plugin):
            key = (lib, d.split("/")[0])
            count[key] = count.get(key, 0) + 1
        for (lib, top), n in sorted(count.items()):
            print(f"{lib}\t{top}\t{n}")
    elif a.cmd == "search":
        rx = re.compile(a.pattern, re.I)
        for lib, d, name, body in patches(a.lib, a.plugin):
            if a.dir and not d.startswith(a.dir):
                continue
            at = attrs(body)
            blob = " ".join([name] + [v for vs in at.values() for v in vs])
            if rx.search(blob):
                desc = " ".join(at.get("Description", []))[:120]
                print(f"{lib}\t{d}\t{name}\tType={','.join(at.get('Type', []))}\t{desc}")
    else:
        make_state(a.plugin, a.lib, a.name, Path(a.base), Path(a.out))
        print("wrote", a.out)


if __name__ == "__main__":
    main()
