"""Моделі виявлення аномальних скорочень: базове правило, XGBoost, 1D-CNN."""
import numpy as np
import torch
from torch import nn

from prepare import FEATURES

# ознаки, які подаються в CNN поруч із формою скорочення
CNN_SIDE = ["rr_ratio", "rr_pre_post", "rel_rr_pre", "rel_rr_post", "rel_qrs_width", "rel_r_amp", "rel_qrs_energy"]


def rule_predict(df):
    """Базовий метод: передчасне скорочення або широкий QRS відносно звичайного для пацієнта."""
    return ((df["rr_ratio"] < 0.85) | (df["rel_qrs_width"] > 1.5)).astype(int).to_numpy()


def rule_score(df):
    """Неперервна «оцінка» правила для PR/ROC-кривих: наскільки сильно порушено пороги."""
    a = np.clip((0.85 - df["rr_ratio"]) / 0.85 + 0.5, 0, 1)
    b = np.clip((df["rel_qrs_width"] - 1.5) / 1.5 + 0.5, 0, 1)
    return np.maximum(a, b).to_numpy()


def prep_waves(waves):
    """Нормування форми кожного скорочення: віднімаємо середнє, ділимо на максимум модуля."""
    w = waves - waves.mean(axis=1, keepdims=True)
    return (w / (np.abs(w).max(axis=1, keepdims=True) + 1e-6)).astype(np.float32)


def side_features(df):
    return np.clip(df[CNN_SIDE].to_numpy(np.float32), 0, 5)


class ECGNet(nn.Module):
    """Три згорткові блоки по формі скорочення + ознаки ритму -> ймовірність аномалії."""

    def __init__(self, channels=32, dropout=0.3, n_side=len(CNN_SIDE)):
        super().__init__()
        c = channels
        self.conv = nn.Sequential(
            nn.Conv1d(1, c, 7, padding=3), nn.BatchNorm1d(c), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(c, c * 2, 5, padding=2), nn.BatchNorm1d(c * 2), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(c * 2, c * 2, 3, padding=1), nn.BatchNorm1d(c * 2), nn.ReLU(),
            nn.AdaptiveAvgPool1d(1),
        )
        self.head = nn.Sequential(
            nn.Linear(c * 2 + n_side, 64), nn.ReLU(), nn.Dropout(dropout), nn.Linear(64, 1))

    def forward(self, wave, side):
        h = self.conv(wave.unsqueeze(1)).squeeze(-1)
        return self.head(torch.cat([h, side], dim=1)).squeeze(-1)


def predict_cnn(model, waves, side, device="cpu", batch=4096):
    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(waves), batch):
            w = torch.from_numpy(waves[i:i + batch]).to(device)
            s = torch.from_numpy(side[i:i + batch]).to(device)
            out.append(torch.sigmoid(model(w, s)).cpu().numpy())
    return np.concatenate(out)


__all__ = ["FEATURES", "CNN_SIDE", "rule_predict", "rule_score", "prep_waves", "side_features", "ECGNet", "predict_cnn"]
