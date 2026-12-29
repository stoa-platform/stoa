# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0

"""The Keycloak theme follows the STOA brand on every page, in light and dark mode."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
THEME = ROOT / "keycloak/themes/stoa"
LOGIN = THEME / "login"
ACCOUNT = THEME / "account"
LAYOUT = LOGIN / "template.ftl"
LOGIN_CSS = LOGIN / "resources/css/stoa-login.css"
ACCOUNT_CSS = ACCOUNT / "resources/css/stoa-account.css"
DARK = "@media (prefers-color-scheme: dark)"

SYSTEM_FONTS = (
    "system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, "
    "sans-serif, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
).split(", ")

# Foreground, background and minimum ratio. WCAG asks 4.5 for text, 3 for borders and focus rings.
CONTRAST = [
    ("text", "surface", 4.5),
    ("text-muted", "surface", 4.5),
    ("text", "surface-muted", 4.5),
    ("text-muted", "surface-muted", 4.5),
    ("link", "surface", 4.5),
    ("link-hover", "surface", 4.5),
    ("on-button", "button", 4.5),
    ("on-button", "button-hover", 4.5),
    ("focus", "surface", 3),
]
LOGIN_CONTRAST = [
    ("on-page", "page-start", 4.5),
    ("on-page", "page-end", 4.5),
    ("text", "field", 4.5),
    ("placeholder", "field", 4.5),
    ("field-border", "field", 3),
    ("field-border", "surface", 3),
    ("error-text", "surface", 4.5),
    ("error-text", "error-surface", 4.5),
    ("warning-text", "warning-surface", 4.5),
    ("success-text", "success-surface", 4.5),
    ("accent-text", "accent-surface", 4.5),
]

# What the Keycloak base pages ask from a theme: class properties, and hardcoded ids and classes.
SECONDARY_PAGES = [
    pytest.param(
        "kcLabelClass kcInputClass kcInputErrorMessageClass kcFormSettingClass #kc-info",
        id="login-reset-password",
    ),
    pytest.param(
        "kcInputGroup kcFormPasswordVisibilityButtonClass kcFormPasswordVisibilityIconShow"
        " kcFormPasswordVisibilityIconHide kcButtonDefaultClass .checkbox",
        id="login-update-password",
    ),
    pytest.param(
        "kcInputClass kcLoginOTPListClass kcFormButtonsClass kcButtonPrimaryClass", id="login-otp"
    ),
    pytest.param(
        "#kc-totp-settings #kc-totp-secret-qr-code #kc-totp-secret-key .required",
        id="login-config-totp",
    ),
    pytest.param(
        ".form-group kcInputClass kcInputHelperTextBeforeClass kcInputClassCheckbox .required",
        id="login-update-profile",
    ),
    pytest.param(
        ".form-group kcInputGroup kcInputErrorMessageClass kcButtonBlockClass .required",
        id="register",
    ),
    pytest.param(".instruction", id="error"),
    pytest.param(".instruction", id="info"),
    pytest.param(
        "kcSelectAuthListItemClass kcAuthenticatorOTPClass kcAuthenticatorPasswordClass",
        id="select-authenticator",
    ),
    pytest.param(
        ".pf-c-alert .pf-m-link #kc-recovery-codes-list", id="login-recovery-authn-code-config"
    ),
    pytest.param("kcFormButtonsWrapperClass kcButtonDefaultClass", id="login-oauth-grant"),
    pytest.param(".form-actions", id="terms"),
    pytest.param("#kc-form-buttons .alert-warning", id="delete-account-confirm"),
    pytest.param("#kc-delete-text .form-actions", id="delete-credential"),
    pytest.param("#kc-link-text .form-actions", id="link-idp-action"),
    pytest.param("#linkAccount kcButtonBlockClass", id="login-idp-link-confirm"),
    pytest.param("#confirmOverride kcButtonBlockClass", id="login-idp-link-confirm-override"),
]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def properties(path: Path) -> dict[str, str]:
    lines = [line.strip() for line in read(path).splitlines()]
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def svgs(path: Path) -> list[str]:
    return re.findall(r"<svg\b.*?</svg>", read(path), re.DOTALL)


def shapes(svg: str) -> list[tuple[str, dict[str, str]]]:
    """What an SVG draws, whether it is written as SVG, HTML or JSX."""
    ignored = {"id", "xmlns", "class", "class-name", "width", "height", "aria-hidden"}
    drawn = []
    for tag, source in re.findall(r"<(\w+)\b([^>]*)>", svg):
        source = re.sub(r'style="stop-color:([^"]+)"', r'stop-color="\1"', source)
        attributes = {
            re.sub("[A-Z]", lambda letter: "-" + letter[0].lower(), name): re.sub(
                r",\s+", ",", value
            )
            for name, value in re.findall(r'([\w-]+)="([^"]*)"', source)
        }
        attributes = {name: value for name, value in attributes.items() if name not in ignored}
        if attributes.get("fill", "").startswith("url("):
            attributes["fill"] = "gradient"
        drawn.append((tag, attributes))
    return drawn


def rules(css: str, media: str = "") -> list[tuple[str, str, str]]:
    """Media query, selector and declarations of every rule."""
    found = []
    for prelude, body in re.findall(
        r"([^{}]+)\{((?:[^{}]|\{[^{}]*\})*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    ):
        prelude = " ".join(prelude.split())
        found += rules(body, prelude) if prelude.startswith("@") else [(media, prelude, body)]
    return found


def palette(path: Path, scheme: str) -> dict[str, str]:
    """The --stoa-* colours that apply in a colour scheme."""
    colours = {}
    for media, selector, body in rules(read(path)):
        if selector.startswith(":root") and (not media or (media == DARK and scheme == "dark")):
            colours.update(re.findall(r"--stoa-([\w-]+):\s*(#[0-9a-f]{6});", body))
    return colours


def contrast(foreground: str, background: str) -> float:
    def luminance(colour: str) -> float:
        channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    darker, lighter = sorted((luminance(foreground), luminance(background)))
    return (lighter + 0.05) / (darker + 0.05)


def test_every_logo_is_the_canonical_mark():
    [canonical] = svgs(ROOT / "shared/components/StoaLogo/StoaLogo.tsx")
    assert svgs(LAYOUT), "The layout must draw the logo, so that every page shows it"
    for path in THEME.rglob("*"):
        if path.suffix in {".ftl", ".svg"}:
            for svg in svgs(path):
                assert shapes(svg) == shapes(canonical), (
                    f"{path.relative_to(THEME)} draws something else"
                )


def test_account_console_shows_the_stoa_name_and_logo():
    account = properties(ACCOUNT / "theme.properties")
    assert "STOA" in account.get("title", ""), "The browser tab shows the title of Keycloak"
    for name in ("logo", "favIcon"):
        # Keycloak appends these paths to the URL of the theme's resources directory.
        assert svgs(ACCOUNT / "resources" / account[name].lstrip("/")), f"{name} is not an SVG logo"


def test_pages_load_nothing_from_other_hosts():
    remote = r"(?:https?:)?//[^\"')\s]+"
    for path in THEME.rglob("*"):
        if path.suffix in {".css", ".ftl", ".properties", ".svg"}:
            source = read(path)
            loaded = re.findall(
                rf"<(?:link|script|img|iframe)\b[^>]*?\b(?:href|src)=\"({remote})", source
            )
            loaded += re.findall(rf"(?:url\(|@import)\s*[\"']?({remote})", source)
            loaded += re.findall(r"fonts\.(?:googleapis|gstatic)\.com", source)
            assert not loaded, f"{path.relative_to(THEME)} loads {loaded}"


@pytest.mark.parametrize("stylesheet", [LOGIN_CSS, ACCOUNT_CSS], ids=["login", "account"])
def test_fonts_are_system_fonts(stylesheet):
    css = read(stylesheet)
    stacks = re.findall(r"(?:font-?family[\w-]*|--stoa-font[\w-]*):\s*([^;]+);", css, re.IGNORECASE)
    families = {
        family.strip(" \n\"'")
        for stack in stacks
        if "var(" not in stack
        for family in stack.split(",")
    }
    assert "system-ui" in families
    assert families <= set(SYSTEM_FONTS)
    assert "@font-face" not in css


@pytest.mark.parametrize("stylesheet", [LOGIN_CSS, ACCOUNT_CSS], ids=["login", "account"])
def test_colours_are_design_tokens(stylesheet):
    tokens = set(re.findall(r"#[0-9a-f]{6}", read(ROOT / "shared/tailwind/tokens.js")))
    used = {
        colour
        for _, _, body in rules(read(stylesheet))
        for colour in re.findall(r"#[0-9a-fA-F]{3,8}\b", body)
    }
    assert used <= tokens | {"#ffffff"}
    assert {"#047857", "#065f46"} <= used, "Buttons and links use the primary emerald"


def test_login_page_and_accents_use_emerald_and_violet():
    for scheme, start, end, accent in [
        ("light", "#047857", "#7c3aed", "#5b21b6"),
        ("dark", "#064e3b", "#4c1d95", "#c4b5fd"),
    ]:
        colours = palette(LOGIN_CSS, scheme)
        assert (colours["page-start"], colours["page-end"], colours["accent-text"]) == (
            start,
            end,
            accent,
        )


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize(
    ("stylesheet", "foreground", "background", "minimum"),
    [(LOGIN_CSS, *pair) for pair in CONTRAST + LOGIN_CONTRAST]
    + [(ACCOUNT_CSS, *pair) for pair in CONTRAST],
    ids=lambda value: value.stem if isinstance(value, Path) else None,
)
def test_contrast_is_accessible(stylesheet, foreground, background, minimum, scheme):
    colours = palette(stylesheet, scheme)
    assert {foreground, background} <= colours.keys()
    assert contrast(colours[foreground], colours[background]) >= minimum


@pytest.mark.parametrize("stylesheet", [LOGIN_CSS, ACCOUNT_CSS], ids=["login", "account"])
def test_light_and_dark_mode_follow_the_browser(stylesheet):
    light, dark = palette(stylesheet, "light"), palette(stylesheet, "dark")
    assert contrast(light["surface"], "#ffffff") < contrast(light["surface"], "#000000")
    assert contrast(dark["surface"], "#ffffff") > contrast(dark["surface"], "#000000")
    schemes = [
        (media, value)
        for media, _, body in rules(read(stylesheet))
        for value in re.findall(r"color-scheme:\s*(\w+)", body)
    ]
    assert schemes == [("", "light"), (DARK, "dark")], (
        "Native controls must follow the colour scheme too"
    )


def test_realm_dark_mode_switch_reaches_the_login_pages():
    # Keycloak only sets the darkMode template variable for themes that declare it.
    assert properties(LOGIN / "theme.properties").get("darkMode") == "true"
    assert "darkMode" in read(LAYOUT)


def test_layout_gives_every_page_the_card_and_its_sections():
    layout = read(LAYOUT)
    card = layout[layout.index('class="stoa-card"') : layout.index('class="stoa-footer"')]
    assert re.findall(r'<#nested "([\w-]+)">', card) == [
        "header",
        "show-username",
        "form",
        "socialProviders",
        "info",
    ]
    assert '<h1 id="kc-page-title"><#nested "header"></h1>' in card
    assert 'class="alert alert-${message.type}"' in card
    assert 'lang="${lang}"' in layout


def test_layout_keeps_the_keycloak_features_pages_depend_on():
    layout = read(LAYOUT)
    assert 'name="tryAnotherWay"' in layout, "Users cannot pick another second factor"
    assert "${url.loginRestartFlowUrl}" in layout, "Users cannot go back to enter another username"
    assert '"rfc4648": "${url.resourcesCommonPath}/vendor/rfc4648/rfc4648.js"' in layout, (
        "Security keys do not work"
    )


@pytest.mark.parametrize("hooks", SECONDARY_PAGES)
def test_secondary_page_is_styled(hooks):
    mapped = properties(LOGIN / "theme.properties")
    styled = {
        name
        for _, selector, _ in rules(read(LOGIN_CSS))
        for name in re.findall(r"[.#][\w-]+", selector)
    }
    hooks = hooks.split()
    unmapped = [hook for hook in hooks if hook.startswith("kc") and hook not in mapped]
    assert not unmapped, "theme.properties must map these to STOA classes"
    names = {f".{name}" for hook in hooks if hook in mapped for name in mapped[hook].split()}
    names |= {hook for hook in hooks if not hook.startswith("kc")}
    assert names - {".kc-feedback-text"} <= styled


def test_every_mapped_class_has_a_style():
    mapped = [
        value
        for name, value in properties(LOGIN / "theme.properties").items()
        if name.startswith("kc")
    ]
    styled = {
        name
        for _, selector, _ in rules(read(LOGIN_CSS))
        for name in re.findall(r"\.([\w-]+)", selector)
    }
    # kc-feedback-text is Keycloak's own marker for error messages. The end-to-end tests read it.
    assert mapped
    assert {name for value in mapped for name in value.split()} - {"kc-feedback-text"} <= styled


def test_account_theme_extends_a_theme_that_keycloak_ships():
    # Keycloak ignores an account theme whose parent is missing. Keycloak 25 removed keycloak.v2.
    assert properties(ACCOUNT / "theme.properties")["parent"] == "keycloak.v3"
    assert not re.findall(r"pf-(?!v5-)[\w-]+", read(ACCOUNT_CSS)), (
        "keycloak.v3 is built on PatternFly 5"
    )


def test_french_messages_match_the_english_ones():
    english, french = (
        properties(LOGIN / f"messages/messages_{language}.properties") for language in ("en", "fr")
    )
    assert english.keys() == french.keys()
    # The layout prints the tagline as text, so markup would be visible.
    assert "<" not in english["loginTitleHtml"] + french["loginTitleHtml"]
