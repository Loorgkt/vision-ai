# Godot 4 3D development

## 3D scene basics
Node3D is the base spatial node. MeshInstance3D needs a Mesh resource
(BoxMesh/SphereMesh/ArrayMesh). Camera3D renders the view; DirectionalLight3D lights it.
Node order matters: children inherit parent transforms.

## Character controllers
extends CharacterBody3D; func _physics_process(delta):
    velocity.y -= gravity * delta
    move_and_slide()
Input.get_vector("left","right","forward","back") returns a Vector2 for movement direction.

## Physics and interaction
Area3D with body_entered signal detects collisions without blocking movement.
RayCast3D casts a line for aiming/interaction. Layers and masks control what collides.
GravityProjectSettings: physics/3d/default_gravity.

## Cameras
SpringArm3D + Camera3D gives a third-person camera that avoids clipping.
Camera3D.current = true makes it active. FOV via fov property; look_at(target) rotates.

## Resources and assets
preload("res://meshes/box.tscn"); load() at runtime. glTF (.glb) imports as scenes.
Environment resource: background mode, ambient light, fog — assigned to WorldEnvironment.

## Export presets
export_presets.cfg defines PC/mobile targets. Running: godot --headless --path . quits after smoke.
For real builds the Godot editor export templates are required (not available server-side).
