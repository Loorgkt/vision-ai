# Unreal Engine basics (Blueprint/C++)

## Project layout
MyGame.uproject (JSON descriptor: EngineAssociation, Modules). Content/ holds .uasset/.umap
(binary — cannot be generated as text). Source/ holds C++ modules.

## Blueprints vs C++
Gameplay logic lives in Blueprints (visual) or C++ classes (AActor, APawn, ACharacter).
Blueprints are binary assets — server-side generation is IMPOSSIBLE; C++ sources are text.

## Core classes
AActor: placeable object. APawn: possessed by a controller. ACharacter: with movement.
GameModeBase defines rules; PlayerController input; HUD/UI via UMG widgets.

## Physics and input
UPrimitiveComponent physics (SetPhysicsLinearVelocity). Enhanced Input (UInputAction) for bindings.
Tick(delta) per frame; TimerManager for delayed calls.

## Honest limitation
Without the Unreal editor, VISION generates project STRUCTURE (uproject, C++ sources,
config) and validates descriptors; scene/Blueprint assets and builds require the editor.
