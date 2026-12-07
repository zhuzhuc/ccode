// ccode production icon: vector geometry refined from the generated concept.
// Usage: swift make_icon.swift [output.png]
import AppKit
let output = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "mac/Resources/AppIcon-1024.png"
let px = 1024, scale: CGFloat = 32
let rep = NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:px,pixelsHigh:px,bitsPerSample:8,
                          samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,
                          bytesPerRow:0,bitsPerPixel:0)!
let graphics = NSGraphicsContext(bitmapImageRep:rep)!
NSGraphicsContext.saveGraphicsState(); NSGraphicsContext.current = graphics
let cg = graphics.cgContext
cg.scaleBy(x:scale,y:scale); cg.translateBy(x:0,y:32); cg.scaleBy(x:1,y:-1)
func color(_ r:CGFloat,_ g:CGFloat,_ b:CGFloat,_ a:CGFloat=1)->CGColor{CGColor(red:r,green:g,blue:b,alpha:a)}
let tile=CGPath(roundedRect:CGRect(x:2.5,y:2.5,width:27,height:27),cornerWidth:6.1,cornerHeight:6.1,transform:nil)
cg.saveGState();cg.addPath(tile);cg.clip()
let paper=CGGradient(colorsSpace:CGColorSpaceCreateDeviceRGB(),colors:[color(1,1,1),color(0.96,0.98,0.99)] as CFArray,locations:[0,1])!
cg.drawLinearGradient(paper,start:CGPoint(x:8,y:3),end:CGPoint(x:25,y:30),options:[.drawsBeforeStartLocation,.drawsAfterEndLocation]);cg.restoreGState()
let curve=CGMutablePath();curve.move(to:CGPoint(x:22.2,y:10.1));curve.addLine(to:CGPoint(x:16.1,y:10.1))
curve.addCurve(to:CGPoint(x:13.8,y:11.05),control1:CGPoint(x:15,y:10.1),control2:CGPoint(x:14.5,y:10.35))
curve.addLine(to:CGPoint(x:9.9,y:14.95));curve.addCurve(to:CGPoint(x:9.9,y:17.05),control1:CGPoint(x:9.15,y:15.7),control2:CGPoint(x:9.15,y:16.3))
curve.addLine(to:CGPoint(x:13.8,y:20.95));curve.addCurve(to:CGPoint(x:16.1,y:21.9),control1:CGPoint(x:14.5,y:21.65),control2:CGPoint(x:15,y:21.9))
curve.addLine(to:CGPoint(x:22.2,y:21.9))
let ribbon=curve.copy(strokingWithWidth:4.5,lineCap:.round,lineJoin:.round,miterLimit:4)
cg.saveGState();cg.addPath(ribbon);cg.clip()
let gradient=CGGradient(colorsSpace:CGColorSpaceCreateDeviceRGB(),colors:[color(0.08,0.32,1),color(0,0.75,0.94),color(0.34,0.96,0.74)] as CFArray,locations:[0,0.5,1])!
cg.drawLinearGradient(gradient,start:CGPoint(x:7,y:21),end:CGPoint(x:25,y:12),options:[.drawsBeforeStartLocation,.drawsAfterEndLocation])
let fold=CGMutablePath();fold.move(to:CGPoint(x:8.5,y:15.8));fold.addLine(to:CGPoint(x:15.1,y:11.9));fold.addLine(to:CGPoint(x:10.9,y:16.1));fold.addLine(to:CGPoint(x:15.1,y:20.1));fold.closeSubpath()
cg.addPath(fold);cg.setFillColor(color(0.03,0.28,0.86,0.24));cg.fillPath();cg.restoreGState()
cg.setStrokeColor(color(0,0.81,0.7));cg.setLineWidth(1.35);cg.setLineCap(.round)
cg.move(to:CGPoint(x:17.1,y:14.3));cg.addLine(to:CGPoint(x:17.1,y:17.7));cg.strokePath()
NSGraphicsContext.restoreGraphicsState()
try rep.representation(using:.png,properties:[:])!.write(to:URL(fileURLWithPath:output))
print("wrote \(output), 1024×1024 RGBA")
