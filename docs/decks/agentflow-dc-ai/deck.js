(() => {
  document.documentElement.classList.add("has-js");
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
  let executionStageTimer = null;
  let wheelAccumulator = 0;
  let wheelLocked = false;
  let wheelTimer = null;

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
    resetExecutionDemo(slides[currentIndex]);
    resetProductDemo(slides[currentIndex]);
    resetImprovementReveal(slides[currentIndex]);
    resetFactoryDemo(slides[currentIndex]);
  }

  function updateExecutionHint(demo, text, label) {
    demo.querySelector("[data-execution-hint]").textContent = text;
    demo.setAttribute("aria-label", label);
  }

  function setExecutionStep(demo, step, runAgent) {
    const nodes = [...demo.querySelectorAll("[data-execution-node]")];
    if (executionStageTimer !== null) {
      clearTimeout(executionStageTimer);
      executionStageTimer = null;
    }
    demo.dataset.step = String(step);
    demo.classList.remove("is-result-ready", "is-running");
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
    if (!runAgent) {
      updateExecutionHint(
        demo,
        `Click panel to run agent ${step + 1}`,
        `Illustrative paystub verification. Click to run agent ${step + 1} of ${nodes.length}.`
      );
      return;
    }
    demo.classList.add("is-running");
    updateExecutionHint(
      demo,
      `Running agent ${step + 1}…`,
      `Running agent ${step + 1} of ${nodes.length}.`
    );
    const finishStage = () => {
      if (Number(demo.dataset.step) !== step) {
        return;
      }
      demo.classList.remove("is-running");
      demo.classList.add("is-result-ready");
      demo.querySelectorAll("[data-memory-entry], [data-history-entry]").forEach(entry => {
        const writtenAt = Number(entry.dataset.memoryEntry ?? entry.dataset.historyEntry);
        entry.classList.toggle("is-written", writtenAt <= step);
      });
      if (step < nodes.length - 1) {
        updateExecutionHint(
          demo,
          `Click panel to run agent ${step + 2}`,
          `Agent ${step + 1} of ${nodes.length} complete. Click to run agent ${step + 2}.`
        );
        return;
      }
      updateExecutionHint(
        demo,
        "Execution complete · click to replay",
        `All ${nodes.length} agents complete. Click to replay from agent 1.`
      );
    };
    if (reducedMotion.matches) {
      finishStage();
      return;
    }
    executionStageTimer = window.setTimeout(finishStage, 700);
  }

  function resetExecutionDemo(slide) {
    if (executionStageTimer !== null) {
      clearTimeout(executionStageTimer);
      executionStageTimer = null;
    }
    const demo = slide.querySelector(".execution-demo");
    if (!demo) {
      return;
    }
    demo.dataset.hasRun = "false";
    setExecutionStep(demo, 0, false);
  }

  function runNextExecutionStep(demo) {
    if (demo.classList.contains("is-running")) {
      return;
    }
    const nodeCount = demo.querySelectorAll("[data-execution-node]").length;
    const hasRun = demo.dataset.hasRun === "true";
    const currentStep = Number(demo.dataset.step);
    const nextStep = hasRun ? (currentStep + 1) % nodeCount : currentStep;
    demo.dataset.hasRun = "true";
    setExecutionStep(demo, nextStep, true);
  }

  function setProductStep(demo, step) {
    const hints = [
      "Click to select Smart Dispute",
      "Click to invoke /smart-dispute",
      "Click to attach the case file",
      "Click to start governed execution",
      "Click to reveal the recorded result",
      "Execution complete · click to replay"
    ];
    const statuses = ["Ready", "Selected", "Waiting", "File ready", "Running", "Complete"];
    const labels = [
      "Concept product demo. Click to select Smart Dispute from the policy catalog.",
      "Smart Dispute selected. Click to invoke the executable policy.",
      "Smart Dispute invoked. Click to attach the case documents.",
      "Case documents attached. Click to start the governed graph execution.",
      "Smart Dispute is running. Click to reveal the recorded result.",
      "Smart Dispute complete with a specialist review outcome. Click to replay the demo."
    ];
    demo.dataset.productStep = String(step);
    demo.querySelector("[data-product-stage]").textContent = String(step).padStart(2, "0");
    demo.querySelector("[data-product-hint]").textContent = hints[step];
    demo.querySelector(".execution-status").textContent = statuses[step];
    demo.setAttribute("aria-label", labels[step]);
  }

  function resetProductDemo(slide) {
    const demo = slide.querySelector(".product-demo");
    if (demo) {
      setProductStep(demo, 0);
    }
  }

  function runNextProductStep(demo) {
    const currentStep = Number(demo.dataset.productStep);
    setProductStep(demo, currentStep >= 5 ? 0 : currentStep + 1);
  }

  function setFactoryStep(demo, step) {
    const hints = [
      "Click to connect the policy source",
      "Click to add test cases and business checks",
      "Click to generate and verify the workflow",
      "Click to run regression and publish",
      "Click to simulate a policy update",
      "Updated workflow released · click to replay"
    ];
    const statuses = ["Ready", "Policy loaded", "Inputs ready", "Generated", "Published", "Updated"];
    const labels = [
      "Agentic Workflow Generator concept demo. Click to connect the policy source.",
      "Policy source connected. Click to add the test dataset and business checks.",
      "Development inputs connected. Click to generate and verify the workflow through the generator APIs.",
      "Workflow package generated. Click to run regression, approval, and publication.",
      "Tested workflow published to the agent catalog. Click to simulate a policy update.",
      "Updated policy regenerated, regression tested, and released as a new catalog version. Click to replay the demo."
    ];
    demo.dataset.factoryStep = String(step);
    demo.querySelector("[data-factory-stage]").textContent = String(step).padStart(2, "0");
    demo.querySelector("[data-factory-hint]").textContent = hints[step];
    demo.querySelector(".factory-status").textContent = statuses[step];
    demo.setAttribute("aria-label", labels[step]);
  }

  function resetFactoryDemo(slide) {
    const demo = slide.querySelector(".factory-demo");
    if (demo) {
      setFactoryStep(demo, 0);
    }
  }

  function runNextFactoryStep(demo) {
    const currentStep = Number(demo.dataset.factoryStep);
    setFactoryStep(demo, currentStep >= 5 ? 0 : currentStep + 1);
  }

  function setImprovementStep(map, step) {
    const tracks = [...map.querySelectorAll(".improvement-track")];
    const hints = [
      "Click to reveal 01 · Graph assurance",
      "Click to reveal 02 · Node execution",
      "Click to reveal 03 · Operational economics",
      "All improvements shown · click to replay"
    ];
    const labels = [
      "Click to reveal improvement 1 of 3: Graph assurance.",
      "Graph assurance revealed. Click to reveal improvement 2 of 3: Node execution.",
      "Node execution revealed. Click to reveal improvement 3 of 3: Operational economics.",
      "All 3 improvements are visible. Click to replay the sequence."
    ];
    const announcements = [
      "No improvements revealed.",
      "Improvement 1 of 3 revealed: Graph assurance.",
      "Improvement 2 of 3 revealed: Node execution.",
      "Improvement 3 of 3 revealed: Operational economics."
    ];
    map.dataset.improvementStep = String(step);
    map.dataset.hint = hints[step];
    map.setAttribute("aria-label", labels[step]);
    map.querySelector("[data-improvement-status]").textContent = announcements[step];
    tracks.forEach((track, index) => {
      track.classList.toggle("is-revealed", index < step);
    });
  }

  function resetImprovementReveal(slide) {
    const map = slide.querySelector(".improvement-map");
    if (map) {
      setImprovementStep(map, 0);
    }
  }

  function runNextImprovementStep(map) {
    const currentStep = Number(map.dataset.improvementStep);
    setImprovementStep(map, currentStep >= 3 ? 0 : currentStep + 1);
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

  document.querySelectorAll(".execution-demo").forEach(demo => {
    demo.addEventListener("click", () => runNextExecutionStep(demo));
    demo.addEventListener("keydown", event => {
      if (!["Enter", " "].includes(event.key)) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      runNextExecutionStep(demo);
    });
  });

  document.querySelectorAll(".product-demo").forEach(demo => {
    demo.addEventListener("click", event => {
      event.stopPropagation();
      demo.focus();
      runNextProductStep(demo);
    });
    demo.addEventListener("keydown", event => {
      if (!["Enter", " "].includes(event.key)) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      runNextProductStep(demo);
    });
  });

  document.querySelectorAll(".factory-demo").forEach(demo => {
    demo.addEventListener("click", event => {
      event.stopPropagation();
      demo.focus();
      runNextFactoryStep(demo);
    });
    demo.addEventListener("keydown", event => {
      if (!["Enter", " "].includes(event.key)) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      runNextFactoryStep(demo);
    });
  });

  document.querySelectorAll(".improvement-map").forEach(map => {
    map.addEventListener("click", event => {
      event.stopPropagation();
      map.focus();
      runNextImprovementStep(map);
    });
    map.addEventListener("keydown", event => {
      if (!["Enter", " "].includes(event.key)) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      runNextImprovementStep(map);
    });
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

  document.addEventListener("wheel", event => {
    if (imageDialog.open) {
      return;
    }
    event.preventDefault();
    if (wheelTimer !== null) {
      clearTimeout(wheelTimer);
    }
    wheelTimer = window.setTimeout(() => {
      wheelAccumulator = 0;
      wheelLocked = false;
      wheelTimer = null;
    }, 280);
    if (wheelLocked) {
      return;
    }
    wheelAccumulator += event.deltaY;
    if (Math.abs(wheelAccumulator) < 60) {
      return;
    }
    wheelLocked = true;
    wheelAccumulator > 0 ? nextSlide() : previousSlide();
    wheelAccumulator = 0;
  }, { passive: false });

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
