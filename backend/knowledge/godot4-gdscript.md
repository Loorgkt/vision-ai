# Godot 4 GDScript and project format

## project.godot (INI-like)
[config] section: config_version = 5. [application] section:
config/name = "My Game", run/main_scene = "res://main.tscn".
Spacing around `=` is allowed: `key = value`.

## Scenes (.tscn)
Header line [gd_scene load_steps=N format=3].
Resources: [ext_resource type="Script" path="res://player.gd" id="1"].
Node blocks: [node name="Player" type="CharacterBody2D"] with script = ExtResource("1").

## GDScript basics
extends Node2D / CharacterBody2D; func _ready(): ... ; func _process(delta): ...
func _physics_process(delta): velocity = ...; move_and_slide()
Signals: signal hit; emit_signal("hit"); connect("hit", callable)

## Input
Input.is_action_pressed("ui_right") / Input.get_axis("ui_left", "ui_right").
Actions are defined in Project Settings > Input Map.

## res:// paths
res:// points at the project root; every referenced path must exist in the project.
Preload: const Coin = preload("res://coin.tscn"); instantiate with Coin.instantiate().
