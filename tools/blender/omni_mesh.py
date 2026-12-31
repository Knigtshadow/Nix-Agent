"""Runs inside Blender: a picture (or a 3D file) becomes one mesh with UVs, written as JSON for Omni Studio.

    blender --background --factory-startup --python omni_mesh.py -- job.json
job: {"src","out","mode":"extrude"|"relief"|"import","depth":0.12,"bevel":0.02,"blend": optional .blend to save}
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import omni_shapes as shapes  # noqa: E402

job = shapes.job
job.update(json.load(open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8")))
bpy.ops.wm.read_factory_settings(use_empty=True)
objects = {"extrude": shapes.extrude, "relief": shapes.relief, "import": shapes.bring_in}[job["mode"]]()
if not objects:
    raise ValueError("no mesh in this file")
shapes.write(objects, job["mode"] == "import")
if job.get("blend"):
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=job["blend"])
