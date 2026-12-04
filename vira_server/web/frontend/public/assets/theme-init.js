(() => {
  const stored = localStorage.getItem("vira-theme") || "system";
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme =
    stored === "system" ? (dark ? "dark" : "light") : stored;
})();
