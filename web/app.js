"use strict";

(() => {
  const form = document.querySelector("#demo-form");
  const input = document.querySelector("#pr-url");
  const status = document.querySelector("#demo-status");
  const sampleList = document.querySelector("#sample-list");
  const serviceState = document.querySelector("#service-state");
  const prPattern = /^https:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+)\/pull\/(\d+)(?:\/(?:files|commits|checks)?)?\/?(?:[?#].*)?$/;

  function normalizedPr(value) {
    const match = prPattern.exec(value.trim());
    return match ? `https://github.com/${match[1]}/${match[2]}/pull/${match[3]}` : null;
  }

  form.addEventListener("submit", (event) => {
    const url = normalizedPr(input.value);
    if (!url) {
      event.preventDefault();
      input.setAttribute("aria-invalid", "true");
      status.textContent = "Enter a valid public GitHub pull request URL.";
      input.focus();
      return;
    }
    input.removeAttribute("aria-invalid");
    input.value = url;
    status.textContent = "Opening the analysis in a new tab…";
  });

  input.addEventListener("input", () => {
    input.removeAttribute("aria-invalid");
    status.textContent = "";
  });

  function addSamples(samples) {
    sampleList.replaceChildren();
    for (const sample of samples) {
      if (!sample || typeof sample.url !== "string" || typeof sample.label !== "string") continue;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "sample-button";
      button.textContent = sample.label;
      button.addEventListener("click", () => {
        input.value = sample.url;
        input.removeAttribute("aria-invalid");
        status.textContent = `${sample.label} selected. Submit to open its analysis.`;
        input.focus();
      });
      sampleList.append(button);
    }
    if (!sampleList.childElementCount) {
      sampleList.textContent = "No samples available.";
    }
  }

  fetch("/api/samples", { headers: { accept: "application/json" } })
    .then((response) => {
      if (!response.ok) throw new Error("Sample request failed.");
      return response.json();
    })
    .then((samples) => {
      if (!Array.isArray(samples)) throw new Error("Sample response was invalid.");
      addSamples(samples);
    })
    .catch(() => {
      sampleList.textContent = "Could not load samples. You can still enter a PR URL above.";
    });

  fetch("/health", { headers: { accept: "application/json" } })
    .then((response) => {
      if (!response.ok) throw new Error("Analyzer unavailable.");
      return response.json();
    })
    .then((health) => {
      serviceState.textContent = health.status === "ok" ? "Analyzer ready" : "Analyzer unavailable";
      serviceState.dataset.state = health.status === "ok" ? "ready" : "down";
    })
    .catch(() => {
      serviceState.textContent = "Analyzer may be waking up";
      serviceState.dataset.state = "down";
    });

  const revealItems = document.querySelectorAll("[data-reveal]");
  document.documentElement.classList.add("js");
  if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const observer = new IntersectionObserver((entries, currentObserver) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          currentObserver.unobserve(entry.target);
        }
      }
    }, { threshold: 0.12 });
    revealItems.forEach((item) => observer.observe(item));
  } else {
    revealItems.forEach((item) => item.classList.add("is-visible"));
  }
})();
