// Task-owned test UI only. Never invoke LocalAuthentication or type globally.
import AppKit
import Foundation
let args = CommandLine.arguments
if args.count != 4 || args[1] != "--native-consumer-task-fixture" { exit(2) }
let operation = args[2], context = args[3]
if operation.count != 32 || context.isEmpty { exit(2) }
func emit(_ object: [String:Any]) {
    if let data = try? JSONSerialization.data(withJSONObject:object,options:[.sortedKeys]) {
        print(String(data:data,encoding:.utf8)!); fflush(stdout)
    }
}
final class Fixture: NSObject {
    let field = NSSecureTextField(frame:NSRect(x:20,y:75,width:360,height:30))
    var window:NSWindow!
    @objc func submit(_ sender:Any?) {
        let matched = field.stringValue == "PUBLIC-NATIVE-CONSUMER-SENTINEL"
        field.stringValue = ""
        emit(["event":"consumed","public_sentinel_matched":matched,"field_cleared":field.stringValue.isEmpty])
        NSApp.stop(nil)
    }
    func run() {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        window=NSWindow(contentRect:NSRect(x:40,y:40,width:400,height:170),styleMask:[.titled,.closable],backing:.buffered,defer:false)
        window.title="Native consumer PUBLIC fixture — NOT authentication"
        window.setAccessibilityIdentifier("native-window-"+operation)
        field.setAccessibilityIdentifier("native-field-"+operation)
        let label=NSTextField(labelWithString:"PUBLIC sentinel only — never a Mac password")
        label.frame=NSRect(x:20,y:120,width:370,height:25)
        let button=NSButton(title:"Verify public sentinel and clear",target:self,action:#selector(submit(_:)))
        button.frame=NSRect(x:20,y:20,width:340,height:30)
        button.setAccessibilityIdentifier("native-submit-"+operation)
        for view in [label,field,button] { window.contentView!.addSubview(view) }
        window.orderFront(nil)
        Timer.scheduledTimer(withTimeInterval:30,repeats:false) { _ in self.field.stringValue="";app.stop(nil) }
        emit(["event":"ready","pid":getpid(),"operation":operation,"context":context])
        app.run()
        field.stringValue="";window.orderOut(nil);window.close()
    }
}
let fixture=Fixture();fixture.run()
