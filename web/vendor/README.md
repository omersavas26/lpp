Vendored browser libraries (served locally so the app works offline):

- `vad/` — @ricky0123/vad-web 0.0.31 (ISC license): bundle.min.js, vad.worklet.bundle.min.js, silero_vad_v5.onnx (Silero VAD, MIT)
- `ort/` — onnxruntime-web 1.22.0 (MIT): ort.wasm.min.js and its wasm files

To upgrade: `npm pack @ricky0123/vad-web@<ver> onnxruntime-web@<ver>` and copy the same files.
