"""Cumulative prompt scopes for reconstruction stages; finer scopes retain all coarser categories."""

GRANULARITIES = ("coarse", "fine", "all")
STAGE_DEFAULTS = {1: "coarse", 2: "coarse", 3: "fine", 4: "all"}


def select_prompts(catalog, stage, granularity=None):
    granularity = granularity or STAGE_DEFAULTS[stage]
    level = GRANULARITIES.index(granularity)
    for category, item in catalog.items():
        if not category.replace("_", "").isalnum() or not item["text"].strip():
            raise ValueError("Expected alphanumeric/underscore category IDs and nonempty text prompts")
        if item.get("min_granularity", "coarse") not in GRANULARITIES:
            raise ValueError(f"Unknown minimum granularity: {category}")
    selected = {key: value for key, value in catalog.items()
                if GRANULARITIES.index(value.get("min_granularity", "coarse")) <= level}
    if not selected:
        raise ValueError("No prompt categories selected at this granularity")
    return selected, {"stage": stage, "granularity": granularity,
                      "final_eligible": stage == 4 and granularity == "all",
                      "selected_categories": list(selected), "excluded_categories": [key for key in catalog if key not in selected]}
