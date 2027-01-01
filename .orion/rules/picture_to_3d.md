# Pictures become 3D (durable rule)

Set by the user on 2027-01-01. Applies to every video, motion graphic and 3D job, in every engine.

1. **Orion Alpha thinks first.** The first thing on any video or graphic design request is Orion Alpha's direction (it is put in front of the request; `studio_brain` with `brief` asks for it again). Start from its plan: style, material, light, render and the blueprint. The user's words, the brand files and saved corrections win over it.
2. **A generated picture is a guide, never the finished shot.** Take it apart with `studio_layers`: every object on its own layer with colour, height, normal and roughness maps, plus a clean background.
3. **Rebuild in 3D.** Put the objects it returns into a `studio_blender` scene. Model by hand (panel, group, text) what has exact edges: products, screens, packaging. Keep a form within about 35 degrees of the front; its back is a guess.
4. **Real materials.** Give each part its own kind from the high-end list (metal, glass, coat, cloth, stone, wax and so on), one hero material, one quiet one, one dark one. Use the light set Alpha names, and a room for reflections.
5. **Move the parts, not the picture.** Each layer has its own keys; wings and leaves `flap`, tails and flames `sway`; the camera moves slowly.
6. **The real logo file only.** It goes through `studio_layers` too and is never redrawn or generated. Words are real text.
7. **Judge, then finish.** Look at single frames with `"quality":"good"` and `"only"`, then render with `"quality":"studio"`; `"full_size":true` gives real 4K.

Exceptions: the user asks for a flat, 2D, hand-drawn or filmed look; screens and labels inside a scene may stay flat pictures; a flat still design (poster, post, card) needs no 3D unless asked.
