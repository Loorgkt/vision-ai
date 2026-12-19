# Unity C# basics (Personal editor)

## Project layout
Assets/ scripts and scenes; ProjectSettings/ProjectVersion.txt pins the editor version.
Assembly definitions (.asmdef) group scripts; scenes are YAML .unity files.

## MonoBehaviour lifecycle
public class Player : MonoBehaviour { void Start() {} void Update() {} }
Transform access: transform.position / transform.Rotate(...).

## Physics and input
Rigidbody2D rb; rb.AddForce(...); OnCollisionEnter2D(Collision2D col) {}
Input.GetAxis("Horizontal") / Input.GetKey(KeyCode.Space).

## Build settings
File > Build Settings: switch platform (Windows/macOS/Linux, Android, iOS, WebGL).
WebGL builds run in the browser; Android needs the free Android SDK via Unity Hub.
iOS builds produce an Xcode project (Xcode + Apple account for device install).
