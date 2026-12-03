// AudioUnit音源の画面を、ウィンドウに出すだけの小さなホスト（認証や音色選びを画面でやるため）。
//   aushow <subtype> <manufacturer> [--load x.aupreset] [--save x.aupreset]
// --save を付けると、ウィンドウを閉じたときに音源の状態を .aupreset に保存する。
import AVFoundation
import AudioToolbox
import Cocoa
import CoreAudioKit

func fourcc(_ s: String) -> OSType { s.utf8.reduce(0) { ($0 << 8) | OSType($1) } }

let a = CommandLine.arguments
guard a.count >= 3 else { print("usage"); exit(2) }
var loadPath: String? = nil, savePath: String? = nil
var i = 3
while i + 1 < a.count {
    if a[i] == "--load" { loadPath = a[i + 1] } else if a[i] == "--save" { savePath = a[i + 1] }
    i += 2
}
let desc = AudioComponentDescription(componentType: kAudioUnitType_MusicDevice, componentSubType: fourcc(a[1]),
                                     componentManufacturer: fourcc(a[2]), componentFlags: 0, componentFlagsMask: 0)

final class Delegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let engine = AVAudioEngine()
    var unit: AVAudioUnit?
    var window: NSWindow?

    func applicationDidFinishLaunching(_ n: Notification) {
        AVAudioUnit.instantiate(with: desc, options: []) { u, err in
            guard let u = u else { print("instantiate failed: \(String(describing: err))"); exit(3) }
            self.unit = u
            self.engine.attach(u)
            self.engine.connect(u, to: self.engine.mainMixerNode, format: nil)
            if let lp = loadPath, let data = try? Data(contentsOf: URL(fileURLWithPath: lp)),
               let st = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any] {
                u.auAudioUnit.fullState = st
            }
            try? self.engine.start()
            u.auAudioUnit.requestViewController { vc in
                DispatchQueue.main.async {
                    guard let vc = vc else { print("no view"); exit(4) }
                    let w = NSWindow(contentViewController: vc)
                    w.title = "AU Host: \(u.auAudioUnit.audioUnitName ?? "?")"
                    w.styleMask = [.titled, .closable, .miniaturizable, .resizable]
                    w.delegate = self
                    w.center()
                    w.makeKeyAndOrderFront(nil)
                    NSApp.activate(ignoringOtherApps: true)
                    self.window = w
                    print("window shown \(w.frame)")
                }
            }
        }
    }

    func windowWillClose(_ n: Notification) {
        if let sp = savePath, let st = unit?.auAudioUnit.fullState,
           let data = try? PropertyListSerialization.data(fromPropertyList: st, format: .xml, options: 0) {
            try? data.write(to: URL(fileURLWithPath: sp))
            print("saved \(sp)")
        }
        engine.stop()
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = Delegate()
app.delegate = delegate
app.run()
