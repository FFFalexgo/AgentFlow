try {
  if (localStorage.getItem("ncv-theme-v2") === "dark") document.documentElement.classList.add("dark");
} catch (error) {
  /* storage unavailable: keep the light default */
}
