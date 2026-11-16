#!/usr/bin/env python3
"""外部変更の読み込み（project.json を外から書き換えたら起動中の LaLa が読み込み直す）の自動確認。

dev版を裏で起動し（`--open` ＋ `--debug-action <ms>:<操作>`）、外から project.json を書き換えて、
アプリのログと保存されたファイルで判定する。合成キーは使わない（JUCE のアプリには届かない）。
設計: docs/plans/2026-11-16-1106-external-reload.md / 手順: VERIFY.md「外部変更の読み込みの確認」

使い方（リポジトリのルートで。先に `mise run build` と `scripts/seed-cli-fixtures.sh`）:
    python3 scripts/verify-external-reload.py [<撮影の出力先フォルダ>]

- ~/Music/daw/0-0-ext-test を毎回 0-0-cli-plain から作り直す（冪等）
- LaLa-dev が起動中なら中止する（ユーザーの作業を巻き込まない）
- 2つ目の筋書きは保存の確認ダイアログのボタンを System Events で押す（アクセシビリティの許可が要る）
"""
import glob, json, os, shutil, subprocess, sys, tempfile, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(REPO, "build/daw_artefacts/Debug/LaLa-dev.app")
SRC = os.path.expanduser("~/Music/daw/0-0-cli-plain")
PROJ = os.path.expanduser("~/Music/daw/0-0-ext-test")
PJ = os.path.join(PROJ, "project.json")
LOGDIR = os.path.expanduser("~/Library/Logs/daw")


def running():
    return subprocess.run(["pgrep", "-x", "LaLa-dev"], capture_output=True).returncode == 0


def read():
    with open(PJ) as f:
        return json.load(f)


def write(obj, indent=None):
    with open(PJ, "w") as f:  # AI のツールと同じく、一時ファイルを経由しない書き込み
        f.write(json.dumps(obj, ensure_ascii=False, indent=indent))


class Run:
    """プロジェクトを作り直してアプリを起動し、ログの project.open を時刻の起点にする"""

    def __init__(self, actions, extra_args=(), silent=False):
        shutil.rmtree(PROJ, ignore_errors=True)
        shutil.copytree(SRC, PROJ)
        if silent:  # 再生する筋書きは -60dB にして音を出さない
            d = read()
            for t in d["tracks"]:
                t["volume"] = 0.001
            write(d)
        before = set(glob.glob(LOGDIR + "/*.log"))
        args = ["open", "-g", "-n", APP, "--args", "--open", PROJ, *extra_args]
        for ms, name in actions:
            args += ["--debug-action", f"{ms}:{name}"]
        subprocess.run(args, check=True)
        self.log = None
        deadline = time.time() + 30
        while time.time() < deadline and self.log is None:
            new = sorted(set(glob.glob(LOGDIR + "/*.log")) - before)
            if new and "project.open" in open(new[-1]).read():
                self.log = new[-1]
            time.sleep(0.05)
        if self.log is None:
            # 「ダウンロード」フォルダの許可ダイアログでメインスレッドが止まっていることがある（VERIFY.md）
            subprocess.run(["pkill", "-x", "LaLa-dev"])
            sys.exit("project.open がログに出ない（許可ダイアログが出ていないか確かめる）")
        self.t0 = time.time()

    def at(self, sec):
        dt = self.t0 + sec - time.time()
        if dt > 0:
            time.sleep(dt)

    def quit(self):
        subprocess.run(["osascript", "-e", 'tell application "LaLa-dev" to quit'], capture_output=True)
        for _ in range(50):
            if not running():
                break
            time.sleep(0.2)

    def lines(self, keys):
        with open(self.log) as f:
            return [l.rstrip() for l in f if any(k in l for k in keys)]


def scenario_ab():
    """⌘Z / ⇧⌘Z の聴き比べ・前の版からの読み込み・保留とトースト・GC の保護・invalid・same"""
    r = Run([(7000, "undo"), (7500, "save"),
             (9000, "redo"), (9200, "undo"), (9400, "redo"), (9600, "save"),
             (10500, "undo"), (14000, "edit"), (17000, "toast"),
             (18500, "undo"), (19000, "save"), (21000, "save")])
    checks = []
    orig = read()
    orig_vol = orig["tracks"][0]["volume"]
    orig_eq = orig["tracks"][0]["fx"]["eq"]["bands"][2]["gain"]
    orig_size = orig["buses"][0]["reverb"]["size"]

    r.at(4.0)  # AI v1: Vox の音量・EQ、Reverb A のサイズ
    v = read()
    v["tracks"][0]["volume"] = 0.3
    v["tracks"][0]["fx"]["eq"]["bands"][2]["gain"] = -4.0
    v["buses"][0]["reverb"]["size"] = 0.9
    write(v)

    r.at(8.0)  # 7.0 ⌘Z → 7.5 保存
    d = read()
    t = d["tracks"][0]
    checks.append(("⌘Z→保存で元の版（音量・EQ・Reverb）",
                   abs(t["volume"] - orig_vol) < 1e-6 and abs(t["fx"]["eq"]["bands"][2]["gain"] - orig_eq) < 1e-6
                   and abs(d["buses"][0]["reverb"]["size"] - orig_size) < 1e-6))

    r.at(10.2)  # 9.0 ⇧⌘Z → 9.2 ⌘Z → 9.4 ⇧⌘Z → 9.6 保存
    d = read()
    checks.append(("⇧⌘Z→保存でAIの版", abs(d["tracks"][0]["volume"] - 0.3) < 1e-6
                   and abs(d["tracks"][0]["fx"]["eq"]["bands"][2]["gain"] + 4.0) < 1e-6
                   and abs(d["buses"][0]["reverb"]["size"] - 0.9) < 1e-6))

    r.at(11.5)  # 10.5 で⌘Z（前の版にいる）→ AI v2
    v = read()
    v["tracks"][0]["volume"] = 0.35
    write(v)

    r.at(15.0)  # 14.0 で手作業（フェーダー）→ AI v3
    v = read()
    v["tracks"][0]["volume"] = 0.2
    write(v)

    r.at(20.0)  # 17.0 トースト → 18.5 ⌘Z → 19.0 保存
    checks.append(("保留→トーストで読み込み→⌘Zで手作業の版", abs(read()["tracks"][0]["volume"] - 0.123) < 1e-6))
    shutil.copy(os.path.join(PROJ, "clip-001.wav"), os.path.join(PROJ, "clip-099.wav"))  # AI が置いた WAV（21.0 保存）

    r.at(22.0)
    checks.append(("保存しても AI が置いた未参照の WAV は消えない", os.path.exists(os.path.join(PROJ, "clip-099.wav"))))
    last_saved = read()
    with open(PJ, "w") as f:
        f.write('{"version": 21, "tracks": [')  # 壊れた JSON

    r.at(24.5)
    write(last_saved, indent=2)  # 同じ中身を整形し直して書く → same

    r.at(26.5)
    r.quit()
    lines = r.lines(("project.external", "debug.action", "edit.undo", "edit.redo", "project.save"))
    text = "\n".join(lines)
    reloads = [l for l in lines if "project.external.reload " in l]
    checks += [
        ("reload が3回（v1・前の版からの v2・トーストの v3）", len(reloads) == 3),
        ("v1 は clipValue（値だけ）", len(reloads) > 0 and "kind=clipValue source=poll" in reloads[0]),
        ("前の版にいるときの v2 は止めずに読む", len(reloads) > 1 and "source=poll" in reloads[1]),
        ("手作業ありの v3 は blocked", "project.external.blocked" in text),
        ("トーストで読む", len(reloads) > 2 and "source=toast" in reloads[2]),
        ("壊れた JSON は invalid reason=parse", "reason=parse" in text),
        ("同じ中身の書き直しは same", "project.external.same" in text),
        ("⌘Zでファイルと同じ中身に戻ると●が消える", "name=undo dirty=0" in text),
        ("保存の確認ダイアログは出ていない", "save_conflict" not in text),
    ]
    return text, checks, r.log


def scenario_dialog(shot_dir):
    """再生中の structure の読み込み・保留のトースト（撮影）・保存の確認ダイアログ"""
    r = Run([(5000, "edit"), (9000, "save")], extra_args=["--play"], silent=True)

    r.at(3.0)  # 再生中に MIDI のノートを動かす
    v = read()
    for t in v["tracks"]:
        if t["type"] == "midi" and t.get("regions") and t["regions"][0]["notes"]:
            t["regions"][0]["notes"][0]["startPpq"] += 240
            break
    write(v)

    r.at(6.5)  # 5.0 で手作業 → 外の変更 → 保留
    v = read()
    v["tracks"][0]["volume"] = 0.002
    write(v)

    r.at(8.0)
    shot = os.path.join(shot_dir, "ext-pending-toast.png")
    out = subprocess.run(["osascript", "-l", "JavaScript", "-e",
                          'ObjC.import("CoreGraphics"); JSON.stringify(ObjC.deepUnwrap(ObjC.castRefToObject('
                          '$.CGWindowListCopyWindowInfo(0, 0))).filter(w=>w.kCGWindowOwnerName==="LaLa-dev" && '
                          'w.kCGWindowBounds.Width>600).map(w=>w.kCGWindowNumber))'],
                         capture_output=True, text=True).stdout
    ids = json.loads(out or "[]")
    if ids:
        subprocess.run(["screencapture", "-x", "-o", "-l", str(ids[0]), shot])

    r.at(10.5)  # 9.0 の保存で確認ダイアログ → 「外の変更を読み込む」
    press = subprocess.run(["osascript", "-e", '''
tell application "System Events" to tell process "LaLa-dev"
    repeat with w in windows
        if exists button "外の変更を読み込む" of w then
            click button "外の変更を読み込む" of w
            return "pressed"
        end if
    end repeat
    return "not found"
end tell'''], capture_output=True, text=True).stdout.strip()

    r.at(12.5)
    r.quit()
    lines = r.lines(("project.external", "debug.action", "transport.play", "session.end"))
    text = "\n".join(lines)
    reloads = [l for l in lines if "project.external.reload " in l]
    checks = [
        ("再生中に structure の読み込み", any("kind=structure source=poll" in l for l in reloads)
         and 0 <= text.find("transport.play") < text.find("kind=structure")),
        ("手作業あり → blocked", "project.external.blocked" in text),
        ("保留中の保存 → 確認ダイアログ", "project.external.save_conflict pending=1" in text),
        ("ダイアログのボタンを押せた", press == "pressed"),
        ("「外の変更を読み込む」→ reload source=dialog", any("source=dialog" in l for l in reloads)),
        ("閉じるときに保存確認で止まらず終了した", "session.end" in text),
        (f"保留のトーストを撮った（{shot}）", os.path.exists(shot)),
    ]
    return text, checks, r.log


def main():
    if not os.path.isdir(APP) or not os.path.isdir(SRC):
        sys.exit("先に mise run build と scripts/seed-cli-fixtures.sh を実行する")
    if running():
        sys.exit("LaLa-dev が起動中（ユーザーの作業を巻き込まないよう中止）")
    shot_dir = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="ext-reload-")
    ok = True
    for name, run in (("聴き比べ・保留・GC・invalid・same", scenario_ab),
                      ("再生中・トースト・確認ダイアログ", lambda: scenario_dialog(shot_dir))):
        text, checks, log = run()
        print(f"==== {name}  (log: {log})")
        print(text)
        for label, cond in checks:
            print(("PASS " if cond else "FAIL ") + label)
            ok = ok and cond
        time.sleep(2)  # 終了の後始末を待ってから次を起動する
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
