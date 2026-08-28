(() => {
  const slides = Array.from(document.querySelectorAll(".slide"));
  const previousButton = document.querySelector("#previous-slide");
  const nextButton = document.querySelector("#next-slide");
  const fullscreenButton = document.querySelector("#toggle-fullscreen");
  const currentLabel = document.querySelector("#current-slide");
  const totalLabel = document.querySelector(".progress-control > span:last-of-type");
  const progressBar = document.querySelector("#progress-bar");
  const announcement = document.querySelector("#slide-announcement");
  const controls = document.querySelector(".deck-controls");
  const deck = document.querySelector(".deck");
  const deckTitle = document.body.dataset.deckTitle || "AgentFlow";
  let currentIndex = 0;
  let controlsIdleTimer;

  function wakeControls() {
    controls.classList.remove("is-idle");
    window.clearTimeout(controlsIdleTimer);
    controlsIdleTimer = window.setTimeout(() => controls.classList.add("is-idle"), 1600);
  }

  function clampIndex(index) {
    return Math.max(0, Math.min(index, slides.length - 1));
  }

  function indexFromHash() {
    const match = window.location.hash.match(/^#slide-(\d+)$/);
    return match ? clampIndex(Number(match[1]) - 1) : 0;
  }

  function slideTitle(slide) {
    const heading = slide.querySelector("h1, h2");
    return heading ? heading.textContent.trim() : "AgentFlow 与图工程";
  }

  function showSlide(index, updateHash = true) {
    currentIndex = clampIndex(index);

    slides.forEach((slide, slideIndex) => {
      const isActive = slideIndex === currentIndex;
      slide.classList.toggle("is-active", isActive);
      slide.setAttribute("aria-hidden", String(!isActive));
    });

    currentLabel.textContent = String(currentIndex + 1).padStart(2, "0");
    progressBar.style.width = String(((currentIndex + 1) / slides.length) * 100) + "%";
    previousButton.disabled = currentIndex === 0;
    nextButton.disabled = currentIndex === slides.length - 1;

    const title = slideTitle(slides[currentIndex]);
    announcement.textContent = "第 " + String(currentIndex + 1) + " 页：" + title;
    document.title = title + " · " + deckTitle;

    if (updateHash) {
      window.history.replaceState(null, "", "#slide-" + String(currentIndex + 1));
    }
  }

  function fitDeck() {
    const scale = Math.min(window.innerWidth / 1600, window.innerHeight / 900);
    document.documentElement.style.setProperty("--deck-scale", String(scale));
    const deckBounds = deck.getBoundingClientRect();
    const rightGutter = Math.max(0, window.innerWidth - deckBounds.right);
    const bottomGutter = Math.max(0, window.innerHeight - deckBounds.bottom);
    document.documentElement.style.setProperty("--deck-controls-right", String(rightGutter + 20) + "px");
    document.documentElement.style.setProperty("--deck-controls-bottom", String(bottomGutter + 20) + "px");
  }

  function moveBy(delta) {
    showSlide(currentIndex + delta);
  }

  async function toggleFullscreen() {
    if (!document.fullscreenElement) {
      await document.documentElement.requestFullscreen();
    } else {
      await document.exitFullscreen();
    }
  }

  previousButton.addEventListener("click", () => moveBy(-1));
  nextButton.addEventListener("click", () => moveBy(1));
  fullscreenButton.addEventListener("click", () => {
    toggleFullscreen().catch(() => {});
  });

  document.addEventListener("keydown", (event) => {
    wakeControls();

    if (["ArrowRight", "PageDown", " "].includes(event.key)) {
      event.preventDefault();
      moveBy(1);
      return;
    }

    if (["ArrowLeft", "PageUp"].includes(event.key)) {
      event.preventDefault();
      moveBy(-1);
      return;
    }

    if (event.key === "Home") {
      event.preventDefault();
      showSlide(0);
      return;
    }

    if (event.key === "End") {
      event.preventDefault();
      showSlide(slides.length - 1);
      return;
    }

    if (event.key.toLowerCase() === "f") {
      event.preventDefault();
      toggleFullscreen().catch(() => {});
    }
  });

  window.addEventListener("hashchange", () => showSlide(indexFromHash(), false));
  window.addEventListener("resize", fitDeck);
  window.addEventListener("pointermove", wakeControls, { passive: true });
  window.addEventListener("touchstart", wakeControls, { passive: true });
  document.addEventListener("fullscreenchange", fitDeck);

  totalLabel.textContent = String(slides.length).padStart(2, "0");
  deck.setAttribute("data-slide-count", String(slides.length));
  fitDeck();
  showSlide(indexFromHash(), false);
  wakeControls();
})();
