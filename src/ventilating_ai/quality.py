"""Self-reported worker model quality metadata and tier ordering."""

QUALITY_TIERS=("basic","standard","high")
QUALITY_RANK={tier:index for index,tier in enumerate(QUALITY_TIERS)}


def validate_profile(model_name, quantization, quality_tier):
    if not isinstance(model_name,str) or not model_name.strip() or len(model_name)>120:
        raise ValueError("model_name must be 1..120 characters")
    if not isinstance(quantization,str) or not quantization.strip() or len(quantization)>40:
        raise ValueError("quantization must be 1..40 characters")
    if not isinstance(quality_tier,str) or quality_tier not in QUALITY_RANK:
        raise ValueError("quality_tier must be basic, standard, or high")
    return {"model_name":model_name.strip(),"quantization":quantization.strip(),"quality_tier":quality_tier}


def meets_minimum(tier, minimum):
    return tier in QUALITY_RANK and minimum in QUALITY_RANK and QUALITY_RANK[tier]>=QUALITY_RANK[minimum]
