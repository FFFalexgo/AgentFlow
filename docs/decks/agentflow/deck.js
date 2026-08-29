(() => {
  const deck = document.querySelector(".deck");
  const slides = [...document.querySelectorAll(".slide")];
  const previousButton = document.getElementById("previous-slide");
  const nextButton = document.getElementById("next-slide");
  const fullscreenButton = document.getElementById("toggle-fullscreen");
  const slideCounter = document.getElementById("current-slide");
  const progressBar = document.getElementById("progress-bar");
  const announcement = document.getElementById("slide-announcement");
  const imageDialog = document.getElementById("image-dialog");
  const dialogImage = imageDialog.querySelector("img");
  const dialogClose = imageDialog.querySelector(".dialog-close");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let currentIndex = 0;
  let touchStartX = null;
  let executionTimer = null;
  let executionStageTimer = null;

  function fitDeck() {
    const scale = Math.min(window.innerWidth / 1600, window.innerHeight / 900);
    deck.style.transform = `translate(-50%, -50%) scale(${scale})`;
  }

  function showSlide(index) {
    currentIndex = Math.max(0, Math.min(index, slides.length - 1));
    slides.forEach((slide, slideIndex) => {
      const active = slideIndex === currentIndex;
      slide.classList.toggle("is-active", active);
      slide.setAttribute("aria-hidden", String(!active));
      if ("inert" in slide) {
        slide.inert = !active;
      }
    });

    const current = String(currentIndex + 1).padStart(2, "0");
    const total = String(slides.length).padStart(2, "0");
    const title = slides[currentIndex].dataset.title;
    slideCounter.textContent = `${current} / ${total}`;
    progressBar.style.width = `${((currentIndex + 1) / slides.length) * 100}%`;
    announcement.textContent = `Slide ${currentIndex + 1} of ${slides.length}: ${title}`;
    previousButton.disabled = currentIndex === 0;
    nextButton.disabled = currentIndex === slides.length - 1;
    startExecutionAnimation(slides[currentIndex]);
  }

  function setExecutionStep(demo, step) {
    const nodes = [...demo.querySelectorAll("[data-execution-node]")];
    if (executionStageTimer !== null) {
      clearTimeout(executionStageTimer);
      executionStageTimer = null;
    }
    demo.dataset.step = String(step);
    demo.classList.remove("is-result-ready");
    demo.querySelector("[data-execution-stage]").textContent = String(step + 1);
    nodes.forEach((node, nodeIndex) => {
      node.classList.toggle("is-current", nodeIndex === step);
      node.classList.toggle("is-complete", nodeIndex < step);
    });
    demo.querySelectorAll("[data-execution-context]").forEach(context => {
      context.classList.toggle("is-current", Number(context.dataset.executionContext) === step);
    });
    demo.querySelectorAll("[data-execution-checkpoint]").forEach(checkpoint => {
      checkpoint.classList.toggle("is-saved", Number(checkpoint.dataset.executionCheckpoint) < step);
    });
    demo.querySelectorAll("[data-memory-entry], [data-history-entry]").forEach(entry => {
      const writtenAt = Number(entry.dataset.memoryEntry ?? entry.dataset.historyEntry);
      entry.classList.toggle("is-written", writtenAt < step);
    });
    const finishStage = () => {
      if (Number(demo.dataset.step) !== step) {
        return;
      }
      demo.classList.add("is-result-ready");
      demo.querySelectorAll("[data-memory-entry], [data-history-entry]").forEach(entry => {
        const writtenAt = Number(entry.dataset.memoryEntry ?? entry.dataset.historyEntry);
        entry.classList.toggle("is-written", writtenAt <= step);
      });
    };
    if (reducedMotion.matches) {
      finishStage();
      return;
    }
    executionStageTimer = window.setTimeout(finishStage, 1400);
  }

  function startExecutionAnimation(slide) {
    if (executionTimer !== null) {
      clearInterval(executionTimer);
      executionTimer = null;
    }
    if (executionStageTimer !== null) {
      clearTimeout(executionStageTimer);
      executionStageTimer = null;
    }
    const demo = slide.querySelector(".execution-demo");
    if (!demo) {
      return;
    }
    const nodeCount = demo.querySelectorAll("[data-execution-node]").length;
    let step = reducedMotion.matches ? nodeCount - 1 : 0;
    setExecutionStep(demo, step);
    if (reducedMotion.matches) {
      return;
    }
    executionTimer = window.setInterval(() => {
      step = (step + 1) % nodeCount;
      setExecutionStep(demo, step);
    }, 3000);
  }

  function nextSlide() {
    showSlide(currentIndex + 1);
  }

  function previousSlide() {
    showSlide(currentIndex - 1);
  }

  function toggleFullscreen() {
    if (document.fullscreenElement) {
      document.exitFullscreen();
      return;
    }
    document.documentElement.requestFullscreen();
  }

  function openImage(button) {
    dialogImage.src = button.dataset.image;
    dialogImage.alt = button.dataset.alt;
    imageDialog.showModal();
  }

  previousButton.addEventListener("click", previousSlide);
  nextButton.addEventListener("click", nextSlide);
  fullscreenButton.addEventListener("click", toggleFullscreen);
  dialogClose.addEventListener("click", () => imageDialog.close());
  imageDialog.addEventListener("click", event => {
    if (event.target === imageDialog) {
      imageDialog.close();
    }
  });

  document.querySelectorAll(".image-button").forEach(button => {
    button.addEventListener("click", () => openImage(button));
  });

  document.addEventListener("keydown", event => {
    if (imageDialog.open) {
      return;
    }
    if (["ArrowRight", "PageDown", " "].includes(event.key)) {
      event.preventDefault();
      nextSlide();
    }
    if (["ArrowLeft", "PageUp"].includes(event.key)) {
      event.preventDefault();
      previousSlide();
    }
    if (event.key === "Home") {
      event.preventDefault();
      showSlide(0);
    }
    if (event.key === "End") {
      event.preventDefault();
      showSlide(slides.length - 1);
    }
    if (event.key.toLowerCase() === "f") {
      event.preventDefault();
      toggleFullscreen();
    }
  });

  document.addEventListener("touchstart", event => {
    touchStartX = event.changedTouches[0].clientX;
  }, { passive: true });

  document.addEventListener("touchend", event => {
    if (touchStartX === null || imageDialog.open) {
      return;
    }
    const distance = event.changedTouches[0].clientX - touchStartX;
    if (Math.abs(distance) > 60) {
      distance < 0 ? nextSlide() : previousSlide();
    }
    touchStartX = null;
  }, { passive: true });

  window.addEventListener("resize", fitDeck);
  document.addEventListener("fullscreenchange", fitDeck);

  fitDeck();
  showSlide(0);
})();
