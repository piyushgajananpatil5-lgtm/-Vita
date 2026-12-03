const grid = document.querySelector("#video-grid");
const emptyState = document.querySelector("#empty-state");
const searchInput = document.querySelector("#search-input");
const countLabel = document.querySelector("#video-count");
const uploadForm = document.querySelector("#upload-form");
const uploadMessage = document.querySelector("#upload-message");
const submitButton = uploadForm.querySelector('button[type="submit"]');
const categoryButtons = [...document.querySelectorAll(".category-chip")];
const avatarColors = ["#d9b48d", "#8db4a0", "#b2a1cf", "#a9bd73", "#d99782", "#8eb3c9"];

let activeCategory = "";
let searchTimer;

function formatSize(bytes) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Just now";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function makeVideoCard(video, index) {
  const card = document.createElement("article");
  card.className = "video-card";

  const frame = document.createElement("div");
  frame.className = "video-frame";
  const player = document.createElement("video");
  player.controls = true;
  player.preload = "metadata";
  player.playsInline = true;
  player.src = `/media/${encodeURIComponent(video.id)}`;
  player.setAttribute("aria-label", video.title);
  frame.append(player);

  const details = document.createElement("div");
  details.className = "video-details";
  const avatar = document.createElement("span");
  avatar.className = "creator-avatar";
  avatar.style.setProperty("--avatar-color", avatarColors[index % avatarColors.length]);
  avatar.textContent = video.title.trim().charAt(0).toUpperCase() || "V";

  const info = document.createElement("div");
  info.className = "video-info";
  const title = document.createElement("h3");
  title.textContent = video.title;
  const metadata = document.createElement("p");
  metadata.textContent = `${formatSize(video.size)} · ${formatDate(video.created_at)}`;
  info.append(title, metadata);
  if (video.description) {
    const description = document.createElement("p");
    description.textContent = video.description;
    info.append(description);
  }
  const category = document.createElement("span");
  category.className = "video-category";
  category.textContent = video.category;
  info.append(category);
  details.append(avatar, info);
  card.append(frame, details);
  return card;
}

async function loadVideos() {
  const params = new URLSearchParams();
  const query = searchInput.value.trim();
  if (query) params.set("q", query);
  if (activeCategory) params.set("category", activeCategory);

  try {
    const response = await fetch(`/api/videos?${params.toString()}`);
    if (!response.ok) throw new Error("Could not load videos. Please try again.");
    const { videos } = await response.json();
    grid.replaceChildren(...videos.map(makeVideoCard));
    emptyState.querySelector("h3").textContent = "It’s a little quiet in here.";
    emptyState.querySelector("p").textContent = "Be the first to share something good.";
    emptyState.classList.toggle("visible", videos.length === 0);
    countLabel.textContent = videos.length === 0
      ? "Your next rabbit hole is waiting."
      : `${videos.length} ${videos.length === 1 ? "video" : "videos"} to get into`;
  } catch (error) {
    grid.replaceChildren();
    emptyState.classList.add("visible");
    emptyState.querySelector("h3").textContent = "We couldn’t load the videos.";
    emptyState.querySelector("p").textContent = error.message;
    countLabel.textContent = "Having trouble connecting.";
  }
}

categoryButtons.forEach((button) => {
  button.addEventListener("click", () => {
    activeCategory = button.dataset.category;
    categoryButtons.forEach((item) => item.classList.toggle("active", item === button));
    loadVideos();
  });
});

searchInput.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadVideos, 180);
});

document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
    event.preventDefault();
    searchInput.focus();
  }
});

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  uploadMessage.textContent = "";
  uploadMessage.classList.remove("error");
  submitButton.disabled = true;
  submitButton.firstElementChild.textContent = "Sharing your video...";

  try {
    const response = await fetch("/api/videos", { method: "POST", body: new FormData(uploadForm) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Your video could not be uploaded.");
    uploadForm.reset();
    activeCategory = "";
    categoryButtons.forEach((button) => button.classList.toggle("active", button.dataset.category === ""));
    searchInput.value = "";
    uploadMessage.textContent = "Your video is live. Nice one!";
    await loadVideos();
    document.querySelector("#videos").scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    uploadMessage.textContent = error.message || "Your video could not be uploaded.";
    uploadMessage.classList.add("error");
  } finally {
    submitButton.disabled = false;
    submitButton.firstElementChild.textContent = "Share your video";
  }
});

loadVideos();
