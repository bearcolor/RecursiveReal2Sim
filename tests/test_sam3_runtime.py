"""Check weight residency at CUDA transfer without allocating GPU memory."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/reconstruct-ply-scene/scripts'))
from sam3_runtime import load_model


class RuntimeTests(unittest.TestCase):
    def test_mixed_weights_preserve_native_float32_ffn_before_cuda_transfer(self):
        model = torch.nn.Module()
        model.backbone = torch.nn.Linear(64, 64)
        model.transformer = torch.nn.Module()
        model.transformer.decoder = torch.nn.Module()
        layer = torch.nn.Module()
        layer.linear1, layer.linear2 = torch.nn.Linear(8, 16), torch.nn.Linear(16, 8)
        model.transformer.decoder.layers = torch.nn.ModuleList([layer])
        preserved = {name: value.clone() for name, value in layer.state_dict().items()}
        ff_bytes = sum(p.numel() * p.element_size() for p in layer.parameters())
        original_bytes = sum(p.numel() * p.element_size() for p in model.parameters())
        transfers = []

        def transfer(device):
            self.assertEqual(device, 'cuda')
            self.assertEqual({p.device.type for p in model.parameters()}, {'cpu'})
            self.assertEqual({p.dtype for p in model.backbone.parameters()}, {torch.bfloat16})
            self.assertEqual({p.dtype for p in layer.parameters()}, {torch.float32})
            for name, value in layer.state_dict().items():
                torch.testing.assert_close(value, preserved[name], rtol=0, atol=0)
            with torch.inference_mode():
                self.assertEqual(layer.linear2(torch.relu(layer.linear1(torch.randn(2, 8)))).dtype, torch.float32)
            transfers.append(sum(p.numel() * p.element_size() for p in model.parameters()))
            return model

        builder = Mock(return_value=model)
        with patch.dict(sys.modules, {'sam3.model_builder': SimpleNamespace(build_sam3_image_model=builder)}):
            with patch.object(model, 'to', side_effect=transfer):
                loaded, precision = load_model(Path('/local/checkpoint.pt'), 'bfloat16')
                self.assertIs(loaded, model)
        builder.assert_called_once_with(checkpoint_path='/local/checkpoint.pt', load_from_HF=False, device='cpu', compile=False)
        self.assertEqual(transfers, [(original_bytes - ff_bytes) // 2 + ff_bytes])
        self.assertEqual(precision['policy'], 'bfloat16_with_decoder_ffn_float32')
        self.assertEqual(precision['float32_modules'], ['transformer.decoder.layers.0.linear1', 'transformer.decoder.layers.0.linear2'])

    def test_default_preserves_float32_builder_path(self):
        model = torch.nn.Linear(8, 4)
        builder = Mock(return_value=model)
        with patch.dict(sys.modules, {'sam3.model_builder': SimpleNamespace(build_sam3_image_model=builder)}):
            loaded, precision = load_model(Path('/local/checkpoint.pt'))
            self.assertIs(loaded, model)
        builder.assert_called_once_with(checkpoint_path='/local/checkpoint.pt', load_from_HF=False, device='cuda', compile=False)
        self.assertEqual({p.dtype for p in model.parameters()}, {torch.float32})
        self.assertEqual(precision['policy'], 'float32')


if __name__ == '__main__':
    unittest.main()
