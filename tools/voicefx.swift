import Foundation
import AVFoundation

let args = CommandLine.arguments
guard args.count == 5,
      let pitch = Float(args[3]),
      let rate = Float(args[4]) else {
    fputs("usage: voicefx in.wav out.wav semitones rate\n", stderr)
    exit(2)
}
let inURL = URL(fileURLWithPath: args[1])
let outURL = URL(fileURLWithPath: args[2])
do {
    let inFile = try AVAudioFile(forReading: inURL)
    let inFormat = inFile.processingFormat
    let engine = AVAudioEngine()
    let player = AVAudioPlayerNode()
    let timePitch = AVAudioUnitTimePitch()
    engine.attach(player)
    engine.attach(timePitch)
    engine.connect(player, to: timePitch, format: inFormat)
    engine.connect(timePitch, to: engine.mainMixerNode, format: inFormat)
    timePitch.pitch = pitch * 100.0
    timePitch.rate = rate
    let maxFrames: AVAudioFrameCount = 4096
    try engine.enableManualRenderingMode(.offline, format: inFormat, maximumFrameCount: maxFrames)
    try engine.start()
    player.scheduleFile(inFile, at: nil)
    player.play()
    let outFile = try AVAudioFile(forWriting: outURL, settings: inFile.fileFormat.settings)
    let buffer = AVAudioPCMBuffer(pcmFormat: engine.manualRenderingFormat, frameCapacity: maxFrames)!
    let expected = AVAudioFramePosition((Double(inFile.length) / Double(rate)).rounded())
    var rendered: AVAudioFramePosition = 0
    var guardCount = 0
    var done = false
    while rendered < expected && guardCount < 100000 && !done {
        guardCount += 1
        let want = AVAudioFrameCount(min(Int64(maxFrames), Int64(expected - rendered)))
        let status = try engine.renderOffline(want, to: buffer)
        switch status {
        case .success:
            if buffer.frameLength == 0 {
                done = true
                break
            }
            if buffer.frameLength > want {
                buffer.frameLength = want
            }
            try outFile.write(from: buffer)
            rendered += AVAudioFramePosition(buffer.frameLength)
        case .insufficientDataFromInputNode:
            done = true
        case .cannotDoInCurrentContext:
            continue
        default:
            throw NSError(domain: "voicefx", code: 1, userInfo: [NSLocalizedDescriptionKey: "render status \(status.rawValue)"])
        }
    }
    player.stop()
    engine.stop()
    print("rendered \(rendered) expected \(expected) frames")
} catch {
    fputs("voicefx error: \(error)\n", stderr)
    exit(1)
}
