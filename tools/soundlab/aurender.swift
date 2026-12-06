// 他社製のAudioUnit音源を、画面を開かずに鳴らしてWAVへ書き出す実験。
//   aurender list   <subtype> <manufacturer>
//   aurender render <subtype> <manufacturer> <notes.json> <out.wav> [--preset N] [--load x.aupreset] [--save x.aupreset]
//                   [--param 番地=値]... [--wait 秒] [--channel N] [--gain 倍率] [--float 1] [--tail 秒]
// notes.json: [{"pitch":60,"start":0.0,"length":1.0,"velocity":80}, ...]（秒。"channel"を付けると、その音だけ別のMIDIチャンネルへ送る）
import AVFoundation
import AudioToolbox

struct Note: Decodable { let pitch: UInt8; let start: Double; let length: Double; let velocity: UInt8; let channel: UInt8? }

func fourcc(_ s: String) -> OSType { s.utf8.reduce(0) { ($0 << 8) | OSType($1) } }
func die(_ m: String, _ code: Int32 = 1) -> Never { FileHandle.standardError.write((m + "\n").data(using: .utf8)!); exit(code) }

let a = CommandLine.arguments
guard a.count >= 4 else { die("usage", 2) }
let desc = AudioComponentDescription(componentType: kAudioUnitType_MusicDevice, componentSubType: fourcc(a[2]),
                                     componentManufacturer: fourcc(a[3]), componentFlags: 0, componentFlagsMask: 0)
guard AudioComponentFindNext(nil, [desc]) != nil else { die("component not found: \(a[2]) \(a[3])", 3) }

let sr = 48000.0
let engine = AVAudioEngine()
let format = AVAudioFormat(standardFormatWithSampleRate: sr, channels: 2)!
let chunk: AVAudioFrameCount = 128
try engine.enableManualRenderingMode(.offline, format: format, maximumFrameCount: chunk)
let inst = AVAudioUnitMIDIInstrument(audioComponentDescription: desc)
engine.attach(inst)
engine.connect(inst, to: engine.mainMixerNode, format: format)
let au = inst.auAudioUnit

if a[1] == "list" {
    let presets = au.factoryPresets ?? []
    print("name=\(au.audioUnitName ?? "?") version=\(au.componentVersion) factoryPresets=\(presets.count) parameters=\(au.parameterTree?.allParameters.count ?? 0)")
    for p in presets { print("\(p.number)\t\(p.name)") }
    for p in au.parameterTree?.allParameters ?? [] {
        print("param\t\(p.address)\t\(p.identifier)\t\(p.displayName)\t\(p.value)\t\(p.minValue)..\(p.maxValue)\t\(p.valueStrings?.joined(separator: "|") ?? "")")
    }
    exit(0)
}
guard a[1] == "render", a.count >= 6 else { die("usage", 2) }
let notes = try JSONDecoder().decode([Note].self, from: Data(contentsOf: URL(fileURLWithPath: a[4])))
let outPath = a[5]
var presetIndex: Int? = nil, loadPath: String? = nil, savePath: String? = nil
var waitSec = 0.0, realtime = false, offlineFlag = false
var channel: UInt8 = 0
var outGain: Float = 1.0
var floatOut = false
var tailSec = 2.5
var paramSets: [(AUParameterAddress, AUValue)] = []
var i = 6
while i + 1 < a.count {
    switch a[i] {
    case "--preset": presetIndex = Int(a[i + 1])
    case "--load": loadPath = a[i + 1]
    case "--save": savePath = a[i + 1]
    case "--channel": channel = UInt8(a[i + 1]) ?? 0       // MIDIチャンネル（0始まり）。Omnisphereは1つの状態に8パート持てて、パートごとにチャンネルが違う
    case "--gain": outGain = Float(a[i + 1]) ?? 1.0       // 書き出す前に掛ける倍率。音源の出力が1.0を超えると24bitへの変換で切れるため
    case "--float": floatOut = a[i + 1] == "1"             // 32bit浮動小数点で書く（1.0を超えても切れない。音量は後で整える用）
    case "--tail": tailSec = Double(a[i + 1]) ?? 2.5       // 最後の音を離してから書き続ける秒数（余韻の長いパッド用）
    case "--param":                                        // 音源のパラメータを「番地=値」で設定する（何度でも書ける）。番地は list で出る
        let kv = a[i + 1].split(separator: "=")
        guard kv.count == 2, let ad = UInt64(kv[0]), let v = Float(kv[1]) else { die("bad --param \(a[i + 1])", 2) }
        paramSets.append((ad, v))
    case "--wait": waitSec = Double(a[i + 1]) ?? 0        // 状態を読ませてから、書き出しを始めるまで待つ秒数（録音の読み込み待ち）
    case "--realtime": realtime = a[i + 1] == "1"          // 実時間の速さで書き出す（ディスクからの読み込みを追い越さない）
    case "--offline": offlineFlag = a[i + 1] == "1"        // 音源に「実時間でない書き出し中」と伝える
    default: die("unknown option \(a[i])", 2)
    }
    i += 2
}

if let lp = loadPath {
    // .aupreset（音源の状態を丸ごと保存したplist）を読み戻す。有料の音源では「一度画面で選んで保存したプリセット」がこれになる
    let data = try Data(contentsOf: URL(fileURLWithPath: lp))
    guard let state = try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] else { die("bad aupreset") }
    au.fullState = state
}
if let n = presetIndex {
    guard let p = (au.factoryPresets ?? []).first(where: { $0.number == n }) else { die("no factory preset \(n)") }
    au.currentPreset = p
}
for (ad, v) in paramSets {
    guard let p = au.parameterTree?.parameter(withAddress: ad) else { die("no parameter \(ad)") }
    p.value = v
}
if offlineFlag { au.isRenderingOffline = true }
try engine.start()
if waitSec > 0 {
    // 読み込みは音源の裏のスレッドで進む。メインのRunLoopも回しながら待つ
    let until = Date().addingTimeInterval(waitSec)
    while Date() < until { RunLoop.current.run(mode: .default, before: Date().addingTimeInterval(0.05)) }
}

var events: [(Double, Bool, UInt8, UInt8, UInt8)] = []
for n in notes { let c = n.channel ?? channel; events.append((n.start, true, n.pitch, n.velocity, c)); events.append((n.start + n.length, false, n.pitch, 0, c)) }
events.sort { $0.0 != $1.0 ? $0.0 < $1.0 : (!$0.1 && $1.1) }
let total = AVAudioFramePosition(((events.last?.0 ?? 0) + tailSec) * sr)
let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: sr, AVNumberOfChannelsKey: 2,
                               AVLinearPCMBitDepthKey: floatOut ? 32 : 24, AVLinearPCMIsFloatKey: floatOut,
                               AVLinearPCMIsBigEndianKey: false]
var file: AVAudioFile? = try AVAudioFile(forWriting: URL(fileURLWithPath: outPath), settings: settings)
let buf = AVAudioPCMBuffer(pcmFormat: engine.manualRenderingFormat, frameCapacity: chunk)!
var idx = 0
let t0 = Date()
while engine.manualRenderingSampleTime < total {
    let now = Double(engine.manualRenderingSampleTime) / sr
    while idx < events.count && events[idx].0 <= now {
        let e = events[idx]
        if e.1 { inst.startNote(e.2, withVelocity: e.3, onChannel: e.4) } else { inst.stopNote(e.2, onChannel: e.4) }
        idx += 1
    }
    let n = min(chunk, AVAudioFrameCount(total - engine.manualRenderingSampleTime))
    if try engine.renderOffline(n, to: buf) != .success { die("render failed", 4) }
    if outGain != 1.0, let ch = buf.floatChannelData {
        for c in 0..<Int(buf.format.channelCount) { for f in 0..<Int(buf.frameLength) { ch[c][f] *= outGain } }
    }
    try file!.write(from: buf)
    if realtime {
        let ahead = Double(engine.manualRenderingSampleTime) / sr - Date().timeIntervalSince(t0)
        if ahead > 0 { Thread.sleep(forTimeInterval: ahead) }
    }
}
file = nil   // 閉じないとヘッダが書かれず、長さ0のファイルになる
if let sp = savePath, let state = au.fullState {
    let data = try PropertyListSerialization.data(fromPropertyList: state, format: .xml, options: 0)
    try data.write(to: URL(fileURLWithPath: sp))
}
engine.stop()
print("wrote \(outPath)")
