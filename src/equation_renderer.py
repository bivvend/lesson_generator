import re
from dataclasses import dataclass
from io import BytesIO


SYMBOLS = dict(zip(
    "Delta delta theta Theta alpha beta gamma lambda mu rho sigma omega pi phi epsilon tau Omega Sigma times div cdot pm circ degree leq geq approx rightarrow".split(),
    "Δ δ θ Θ α β γ λ μ ρ σ ω π φ ε τ Ω Σ × ÷ · ± ° ° ≤ ≥ ≈ →".split(),
))
SYMBOLS.update({
    "eta": "η", "kappa": "κ", "nu": "ν", "xi": "ξ", "chi": "χ",
    "psi": "ψ", "Phi": "Φ", "Gamma": "Γ", "Lambda": "Λ", "Pi": "Π",
    "varepsilon": "ϵ", "varphi": "ϕ", "vartheta": "ϑ",
})


@dataclass
class MathRun:
    text: str
    baseline: int = 0


def editable_math(expression: str) -> list[MathRun] | None:
    """Return native runs for simple notation; defer complex TeX to MathText."""
    if expression.startswith(r"\boxed{") and expression.endswith("}"):
        expression = expression[len(r"\boxed{"):-1]
    expression = re.sub(r"\\(?:mathrm|text|operatorname|boxed)\{([^{}]*)\}", r"\1", expression)
    expression = re.sub(r"\\(?:left|right)\b", "", expression)
    def symbol(match: re.Match) -> str:
        value = SYMBOLS.get(match[1])
        if value is None:
            return match[0]
        return value if value.isalpha() else value + match[2]

    expression = re.sub(r"\\([A-Za-z]+)( ?)", symbol, expression)
    expression = re.sub(r"\\[,;: ]", " ", expression)
    if "\\" in expression:
        return None
    runs = []
    end = 0
    for match in re.finditer(r"([_^])(?:\{([^{}]+)\}|([^{}_^]))", expression):
        runs.append(MathRun(expression[end:match.start()]))
        value = (match[2] or match[3]).replace("-", "−")
        baseline = 30000 if match[1] == "^" else -25000
        runs.append(MathRun(value, 0 if value == "°" else baseline))
        end = match.end()
    runs.append(MathRun(expression[end:]))
    if any(re.search(r"[{}^_]", run.text) for run in runs):
        return None
    return [run for run in runs if run.text]


def equation_rows(expression: str) -> list[str]:
    expression = re.sub(r"\\(?:begin|end)\{(?:aligned|align\*?|gathered|split)\}", "", expression)
    rows = re.split(r"\\\\(?:\[[^\]]*\])?|\\qquad\b", expression)
    return [row.replace("&", "").strip() for row in rows if row.strip()]


def equation_png(expression: str, *, dpi: int, size: float, font: str) -> tuple[BytesIO, float, float]:
    from matplotlib import rc_context
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import math_to_image
    from PIL import Image

    expression = " ".join(expression.split())
    # MathText does not support boxed; keep the enclosed maths.
    expression = expression.replace(r"\boxed", "").replace(r"\degree", r"^{\circ}")
    image = BytesIO()
    with rc_context({"savefig.transparent": True, "savefig.pad_inches": 0}):
        math_to_image(
            "$" + expression + "$", image, dpi=dpi, format="png",
            prop=FontProperties(size=size, math_fontfamily=font),
        )
    image.seek(0)
    with Image.open(image) as picture:
        width, height = picture.size
    image.seek(0)
    return image, width / dpi, height / dpi
