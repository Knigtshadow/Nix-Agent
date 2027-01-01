# Where these models come from

`motion/reader.onnx`, `coder/reader.onnx` and `blender/reader.onnx` are fine-tuned and compressed versions of
[intfloat/multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small), which is published under the MIT license.
The matching `reader_tokens.json` files hold the word list of that model.

`blender/atlas.json` was read from an installed Blender 5.2 by `tools/blender/know_blender.py`.
Part of the practice questions and briefs was written with the help of other language models.
