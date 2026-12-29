from .base import MomentumConfig, MomentumStrategy
from .kr_etf_momentum import KRETFDualMomentum
from .us_trend_vol import USTrendVol

REGISTRY = {
    "us_trend_vol": USTrendVol,
    "kr_etf_dual_momentum": KRETFDualMomentum,
}


def build_strategy(name: str, cfg: dict | None = None) -> MomentumStrategy:
    if name not in REGISTRY:
        raise KeyError(f"알 수 없는 전략 {name}. 사용 가능: {list(REGISTRY)}")
    return REGISTRY[name].from_config(cfg)


__all__ = ["MomentumConfig", "MomentumStrategy", "USTrendVol", "KRETFDualMomentum", "REGISTRY", "build_strategy"]
