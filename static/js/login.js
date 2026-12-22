const loginTab = document.getElementById("login-tab");
const registerTab = document.getElementById("register-tab");
const loginPanel = document.getElementById("login-panel");
const registerPanel = document.getElementById("register-panel");
const loginForm = document.getElementById("login-form");
const registerForm = document.getElementById("register-form");
const loginButton = document.getElementById("login-button");
const registerButton = document.getElementById("register-button");
const registerEmployeeLink = document.getElementById("register-employee-link");
const registerApproverLink = document.getElementById("register-approver-link");
const loginError = document.getElementById("login-error");
const registerError = document.getElementById("register-error");
const roleInputs = Array.from(document.querySelectorAll('input[name="role"]'));
const approverCodeWrap = document.getElementById("approver-code-wrap");
const approverCode = document.getElementById("approver-code");
const avatarInput = document.getElementById("avatar");
const avatarPreview = document.getElementById("avatar-preview");
const avatarFilename = document.getElementById("avatar-filename");
const MAX_AVATAR_BYTES = 2 * 1024 * 1024;

function showError(element, message) {
  element.textContent = message;
  element.hidden = false;
}

function clearError(element) {
  element.textContent = "";
  element.hidden = true;
}

function activateTab(registerMode, focusPanel = true) {
  loginTab.classList.toggle("active", !registerMode);
  registerTab.classList.toggle("active", registerMode);
  loginTab.tabIndex = registerMode ? -1 : 0;
  registerTab.tabIndex = registerMode ? 0 : -1;
  loginTab.setAttribute("aria-selected", String(!registerMode));
  registerTab.setAttribute("aria-selected", String(registerMode));
  loginPanel.hidden = registerMode;
  registerPanel.hidden = !registerMode;
  clearError(loginError);
  clearError(registerError);
  if (focusPanel) requestAnimationFrame(() => {
    const target = registerMode
      ? document.getElementById("register-nickname")
      : document.getElementById("login-nickname");
    target.focus();
  });
}

loginTab.addEventListener("click", () => activateTab(false));
registerTab.addEventListener("click", () => activateTab(true));
document.querySelector(".tabs").addEventListener("keydown", (event) => {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const tabs = [loginTab, registerTab];
  const currentIndex = tabs.indexOf(document.activeElement);
  let nextIndex = currentIndex < 0 ? 0 : currentIndex;
  if (event.key === "ArrowRight") nextIndex = (currentIndex + 1) % tabs.length;
  if (event.key === "ArrowLeft") nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
  if (event.key === "Home") nextIndex = 0;
  if (event.key === "End") nextIndex = tabs.length - 1;
  activateTab(nextIndex === 1, false);
  tabs[nextIndex].focus();
});

document.querySelectorAll("[data-toggle-for]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.toggleFor);
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    button.textContent = showing ? "显示" : "隐藏";
    button.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
    input.focus();
  });
});

function bindCapsLock(input, hint) {
  const update = (event) => {
    if (typeof event.getModifierState === "function") {
      hint.hidden = !event.getModifierState("CapsLock");
    }
  };
  input.addEventListener("keydown", update);
  input.addEventListener("keyup", update);
}

bindCapsLock(
  document.getElementById("login-password"),
  document.getElementById("login-caps")
);
bindCapsLock(
  document.getElementById("register-password"),
  document.getElementById("register-caps")
);

document.getElementById("login-nickname").addEventListener("input", () => clearError(loginError));
document.getElementById("login-password").addEventListener("input", () => clearError(loginError));
registerForm.addEventListener("input", () => clearError(registerError));

function selectedRole() {
  const selected = roleInputs.find((input) => input.checked);
  return selected ? selected.value : "warehouse_keeper";
}

function updateRoleFields() {
  const isApprover = selectedRole() === "supervisor";
  roleInputs.forEach((input) => {
    input.closest(".role-option").classList.toggle("selected", input.checked);
  });
  approverCodeWrap.hidden = !isApprover;
  approverCode.required = isApprover;
  if (!isApprover) approverCode.value = "";
  clearError(registerError);
}

function selectRole(role) {
  roleInputs.forEach((input) => {
    input.checked = input.value === role;
  });
  updateRoleFields();
}

roleInputs.forEach((input) => input.addEventListener("change", updateRoleFields));

function openRegistration(role) {
  selectRole(role);
  activateTab(true);
  requestAnimationFrame(() => {
    const target = role === "supervisor"
      ? approverCode
      : document.getElementById("register-nickname");
    target.focus();
  });
}

registerEmployeeLink.addEventListener("click", () => openRegistration("warehouse_keeper"));
registerApproverLink.addEventListener("click", () => openRegistration("supervisor"));

avatarInput.addEventListener("change", () => {
  clearError(registerError);
  avatarPreview.replaceChildren("货");
  avatarFilename.textContent = "未选择文件";
  const file = avatarInput.files[0];
  if (!file) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    showError(registerError, "头像仅支持 JPG、PNG 或 WebP");
    avatarInput.value = "";
    return;
  }
  if (file.size > MAX_AVATAR_BYTES) {
    showError(registerError, "头像文件不能超过 2 MB");
    avatarInput.value = "";
    return;
  }
  const reader = new FileReader();
  reader.onload = () => {
    avatarFilename.textContent = file.name;
    const image = document.createElement("img");
    image.src = String(reader.result);
    image.alt = "头像预览";
    avatarPreview.replaceChildren(image);
  };
  reader.onerror = () => {
    avatarFilename.textContent = "未选择文件";
    showError(registerError, "无法读取头像，请重新选择");
  };
  reader.readAsDataURL(file);
});

async function readDataUrl(file) {
  if (!file) return null;
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("无法读取头像，请重新选择"));
    reader.readAsDataURL(file);
  });
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (loginButton.disabled) return;
  clearError(loginError);
  const nickname = document.getElementById("login-nickname").value.trim();
  const password = document.getElementById("login-password").value;
  if (!nickname) {
    showError(loginError, "请输入昵称");
    document.getElementById("login-nickname").focus();
    return;
  }
  if (!password) {
    showError(loginError, "请输入密码");
    document.getElementById("login-password").focus();
    return;
  }

  loginButton.disabled = true;
  loginButton.textContent = "登录中…";
  try {
    const response = await fetch("/auth/login", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({nickname, password})
    });
    const data = await response.json().catch(() => ({}));
    if (response.ok && data.status === "ok") {
      window.location.replace(data.redirect || "/");
      return;
    }
    if (response.status === 401) {
      showError(loginError, "账号或密码错误，请重试");
    } else if (response.status === 429) {
      showError(loginError, "尝试次数过多，请稍后再试");
    } else {
      showError(loginError, data.reply || "登录失败，请稍后重试");
    }
    document.getElementById("login-password").select();
  } catch {
    showError(loginError, "网络异常，请稍后重试");
  } finally {
    loginButton.disabled = false;
    loginButton.textContent = "登录";
  }
});

registerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (registerButton.disabled) return;
  clearError(registerError);
  const nickname = document.getElementById("register-nickname").value.trim();
  const password = document.getElementById("register-password").value;
  const confirm = document.getElementById("register-confirm").value;
  const role = selectedRole();
  const approverRegistrationCode = approverCode.value;
  if (nickname.length < 2 || nickname.length > 24) {
    showError(registerError, "昵称长度应为 2-24 个字符");
    document.getElementById("register-nickname").focus();
    return;
  }
  if (password.length < 8) {
    showError(registerError, "密码至少需要 8 个字符");
    document.getElementById("register-password").focus();
    return;
  }
  if (password !== confirm) {
    showError(registerError, "两次输入的密码不一致");
    document.getElementById("register-confirm").focus();
    return;
  }
  if (role === "supervisor" && !approverRegistrationCode) {
    showError(registerError, "请输入审批人注册码");
    approverCode.focus();
    return;
  }

  registerButton.disabled = true;
  registerButton.textContent = "注册中…";
  try {
    const avatarDataUrl = await readDataUrl(avatarInput.files[0]);
    const response = await fetch("/auth/register", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        nickname,
        password,
        role,
        approver_code: role === "supervisor" ? approverRegistrationCode : null,
        avatar_data_url: avatarDataUrl
      })
    });
    const data = await response.json().catch(() => ({}));
    if (response.ok && data.status === "ok") {
      window.location.replace(data.redirect || "/");
      return;
    }
    if (response.status === 429) {
      showError(registerError, "尝试次数过多，请稍后再试");
    } else {
      showError(registerError, data.reply || "注册失败，请检查填写内容");
    }
  } catch (error) {
    showError(registerError, error.message || "网络异常，请稍后重试");
  } finally {
    registerButton.disabled = false;
    registerButton.textContent = "注册并登录";
  }
});

window.addEventListener("load", () => {
  const mode = new URLSearchParams(window.location.search).get("mode");
  if (mode === "approver") {
    openRegistration("supervisor");
  } else if (mode === "register") {
    openRegistration("warehouse_keeper");
  } else {
    document.getElementById("login-nickname").focus();
  }
});
