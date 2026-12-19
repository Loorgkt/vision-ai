# Unity 3D development (C#)

## Scene and GameObjects
A scene is a YAML .unity file. GameObject + Components (Transform, MeshRenderer, Rigidbody).
Prefab = reusable GameObject saved as .prefab under Assets/.

## Scripts and lifecycle
public class Player : MonoBehaviour { void Awake(){} void Update(){} void FixedUpdate(){} }
Physics in FixedUpdate; input/animation in Update. SerializeField exposes fields in the Editor.

## Physics 3D
Rigidbody rb; rb.AddForce(...); void OnCollisionEnter(Collision col) {}
CharacterController.Move(Vector3 motion) for capsule controllers. Physics.Raycast for aiming.

## Camera and UI
Camera.main follows via script (transform.position = target + offset).
Canvas + Button/Text (UnityEngine.UI) for menus; Time.timeScale = 0 pauses.

## Saving
JsonUtility.ToJson(state) -> PlayerPrefs.SetString or File.WriteAllText(Application.persistentDataPath).

## Builds
File > Build Settings: Windows/macOS/Linux standalone, Android (SDK), iOS (Xcode).
Server-side Unity builds are impossible without the editor — VISION packages sources only.
