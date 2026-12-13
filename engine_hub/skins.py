"""Colour skins for Engine Hub. Pure data, reusable by any Qt program.
Each skin gives every colour the window uses. The first one is the default."""

ORDER = ["Deep Current", "Ember Core", "Bore-ealis", "Neon Tensor", "Golden Token",
         "Cherry Kernel", "Void Pipeline", "Quiet Quanta", "Glacier Cache", "Paper Tiger"]

# keys: bg1 bg2 bg3 (window gradient), card, inner, input, border, border2, btn, btnh, sel,
#       accent, purple, green, text, dim, line, combo
SKINS = {
    "Deep Current": dict(
        note="The original: deep navy water with a bright cyan current.",
        bg1="#0b1530", bg2="#0a1124", bg3="#0c0f22", card="#0f1a33", inner="#0d172d", input="#0a1327",
        border="#1a2a4a", border2="#2a3f6b", btn="#0f1d38", btnh="#18305a", sel="#15508f",
        accent="#3fd0ff", purple="#8a5cff", green="#38e07b", text="#e8f1ff", dim="#93a8c9", line="#1f3358",
        combo="#a8dcff"),
    "Ember Core": dict(
        note="Charcoal with a glowing orange core, like a GPU under full load.",
        bg1="#1a1008", bg2="#140c07", bg3="#100a08", card="#22150c", inner="#1c1009", input="#150d07",
        border="#3b2414", border2="#5a3a20", btn="#27170c", btnh="#3d2412", sel="#7a3a10",
        accent="#ff9a3c", purple="#ff5c5c", green="#7be07b", text="#fff1e4", dim="#c9a98c", line="#4a2f1b",
        combo="#ffd2a6"),
    "Bore-ealis": dict(
        note="Northern lights over a cold forest. A pun on the bore of a cylinder, and the aurora.",
        bg1="#07191a", bg2="#061413", bg3="#08110f", card="#0b2223", inner="#091b1c", input="#071516",
        border="#143a3b", border2="#1f5b5a", btn="#0b2627", btnh="#12403f", sel="#0f6a62",
        accent="#3ff0c0", purple="#7ee05c", green="#5cf09a", text="#e4fff6", dim="#8fc4b6", line="#17504d",
        combo="#aef5df"),
    "Neon Tensor": dict(
        note="Night-club magenta and electric violet for people who like their tensors loud.",
        bg1="#180a2e", bg2="#120824", bg3="#0e0820", card="#1d0f38", inner="#170c2e", input="#110924",
        border="#3a1d63", border2="#5a2e95", btn="#1f1040", btnh="#341a66", sel="#6a1fa8",
        accent="#ff4fd8", purple="#9a6cff", green="#4fffa8", text="#fbeaff", dim="#b79bd6", line="#4a2679",
        combo="#ffc2f1"),
    "Golden Token": dict(
        note="Dark brown and warm gold, because every token is worth something.",
        bg1="#1a1606", bg2="#141105", bg3="#100d05", card="#221c08", inner="#1c1707", input="#151205",
        border="#3b3210", border2="#5e5018", btn="#271f09", btnh="#3f3410", sel="#7a6210",
        accent="#ffd24a", purple="#ffa23a", green="#a4e05c", text="#fff8e0", dim="#cbbd8a", line="#4d4114",
        combo="#ffe9a3"),
    "Cherry Kernel": dict(
        note="Deep crimson with rose highlights. Sweet, sharp and just a little bit dangerous.",
        bg1="#240a14", bg2="#1c0810", bg3="#14060d", card="#2c0f1b", inner="#240c16", input="#1a0911",
        border="#4a1a2c", border2="#732a45", btn="#31101e", btnh="#4d1a2f", sel="#8a1f46",
        accent="#ff5c8a", purple="#c05cff", green="#5cf09a", text="#ffe9f0", dim="#cb98aa", line="#5a2038",
        combo="#ffc2d4"),
    "Void Pipeline": dict(
        note="Almost pure black, with a violet thread running through it.",
        bg1="#0a0a10", bg2="#07070c", bg3="#050508", card="#101018", inner="#0c0c14", input="#08080e",
        border="#1d1d2c", border2="#34345a", btn="#12121e", btnh="#1e1e36", sel="#3a2a8a",
        accent="#9a7cff", purple="#6a5cff", green="#5cf09a", text="#ececff", dim="#9a9ac0", line="#26263c",
        combo="#cfc4ff"),
    "Quiet Quanta": dict(
        note="Calm greys with one soft blue. For long days and tired eyes.",
        bg1="#17191c", bg2="#131517", bg3="#101214", card="#1d2024", inner="#191c20", input="#14161a",
        border="#2a2e35", border2="#3d434d", btn="#1f2328", btnh="#2d333b", sel="#3a4a63",
        accent="#8fb4e0", purple="#9a9ac8", green="#7bd09a", text="#e6e9ee", dim="#98a0ac", line="#2f343c",
        combo="#c4d6ec"),
    "Glacier Cache": dict(
        note="A light, icy skin: white-blue snow with a cool blue accent.",
        bg1="#eaf3fb", bg2="#e2edf8", bg3="#dce8f4", card="#f7fbff", inner="#edf4fb", input="#ffffff",
        border="#c3d6ea", border2="#9db9d6", btn="#e4eefa", btnh="#d0e2f5", sel="#bcd8f2",
        accent="#0a78c8", purple="#6a4cd8", green="#12994a", text="#0e2238", dim="#4f6682", line="#b8cde3",
        combo="#0a4f86"),
    "Paper Tiger": dict(
        note="Warm paper white with ink-black text. Looks soft, reads strong.",
        bg1="#f6f1e6", bg2="#f1ebde", bg3="#ece5d6", card="#fffcf5", inner="#f7f1e3", input="#ffffff",
        border="#d8ceb6", border2="#b7a98a", btn="#f1e9d6", btnh="#e6dbc0", sel="#f0d9a8",
        accent="#c4560a", purple="#8a4cc8", green="#1f8f3a", text="#2a2418", dim="#7a6f58", line="#d3c7aa",
        combo="#8a3a06"),
}
DEFAULT = ORDER[0]


def get(name):
    return SKINS.get(name) or SKINS[DEFAULT]


def apply(name, module):
    """Copy the skin's colours into the module's upper-case colour variables."""
    k = get(name)
    for key, var in (("accent", "ACCENT"), ("purple", "PURPLE"), ("green", "GREEN"), ("text", "TEXT"),
                     ("dim", "DIM"), ("line", "LINE"), ("card", "CARD"), ("bg2", "BG"), ("inner", "INNER"),
                     ("input", "INPUT"), ("border", "BORDER"), ("border2", "BORDER2"), ("btn", "BTN"),
                     ("btnh", "BTNH"), ("sel", "SEL"), ("combo", "COMBO"), ("bg1", "BG1"), ("bg3", "BG3")):
        setattr(module, var, k[key])
    module.SKIN = name if name in SKINS else DEFAULT


def is_light(name):
    c = get(name)["bg2"].lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return (r * 299 + g * 587 + b * 114) / 1000 > 140
