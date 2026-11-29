// Managed by chezmoi (.chezmoitemplates/firefox-user.js), shared by every
// Firefox profile. Firefox applies this on each startup, overriding anything
// changed in Settings or about:config.

// Fonts: use the fontconfig generics (~/.config/fontconfig/fonts.conf)
// instead of naming families here.
user_pref("font.default.x-western", "sans-serif");
user_pref("font.name.serif.x-western", "serif");
user_pref("font.name.sans-serif.x-western", "sans-serif");
user_pref("font.name.monospace.x-western", "monospace");
user_pref("font.size.variable.x-western", 16);
user_pref("font.size.monospace.x-western", 13);

// Toolbars: normal density (0 normal, 1 compact, 2 touch). Sway draws no
// titlebar, so keep the tabs out of it.
user_pref("browser.compactmode.show", true);
user_pref("browser.uidensity", 0);
user_pref("browser.tabs.inTitlebar", 0);
user_pref("widget.gtk.overlay-scrollbars.enabled", false);

// Reopen the previous session's windows and tabs on startup.
user_pref("browser.startup.page", 3);
