"""Load SAM 3 with an explicit weight dtype while preserving its inference configuration."""

MODEL_DTYPES = ("float32", "bfloat16")


def load_model(checkpoint, model_dtype="float32"):
    from sam3.model_builder import build_sam3_image_model

    # SAM's position-encoding constructor still creates CUDA caches. Only model weights are loaded on CPU here.
    model = build_sam3_image_model(checkpoint_path=str(checkpoint), load_from_HF=False,
                                  device="cpu" if model_dtype == "bfloat16" else "cuda", compile=False)
    precision = {"policy": "float32", "default_weight_dtype": "float32", "float32_modules": []}
    if model_dtype == "bfloat16":
        # Native decoder.forward_ffn disables CUDA autocast. Preserve original FP32 values, not a BF16 round trip.
        paths = [f"transformer.decoder.layers.{index}.{name}" for index in range(len(model.transformer.decoder.layers))
                 for name in ("linear1", "linear2")]
        originals = {path: {key: value.clone() for key, value in model.get_submodule(path).state_dict().items()} for path in paths}
        model.bfloat16()
        for path, state in originals.items():
            model.get_submodule(path).float().load_state_dict(state)
        model = model.to("cuda")
        precision = {"policy": "bfloat16_with_decoder_ffn_float32", "default_weight_dtype": "bfloat16",
                     "float32_modules": paths, "reason": "Native TransformerDecoderLayer.forward_ffn disables CUDA autocast"}
    return model, precision
