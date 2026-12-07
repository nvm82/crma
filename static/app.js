const categories = ["Breeder", "Broiler", "Layer", "GP"];
const addressFields = [
  ["address_line_1", "Address Line 1"],
  ["address_line_2", "Address Line 2 (Optional)"],
  ["landmark", "Landmark (Optional)"],
  ["country", "Country"],
  ["state", "State"],
  ["district", "District"],
  ["city", "City / Town"],
  ["locality", "Area / Locality"],
  ["pin_code", "PIN Code"],
];
const formOverlay = document.querySelector("#form-overlay");
const profileOverlay = document.querySelector("#profile-overlay");
const orderOverlay = document.querySelector("#order-overlay");
const dcrViewOverlay = document.querySelector("#dcr-view-overlay");
const farmForm = document.querySelector("#farm-form");
const formError = document.querySelector("#form-error");
const orderFormError = document.querySelector("#order-form-error");
const dcrFormError = document.querySelector("#dcr-form-error");
let editingFarmId = null;
let currentFarmId = null;
let searchTimer = null;
let toastTimer = null;
let productCatalog = [];
let productCatalogError = "";
let activeProductInput = null;
let activeProductRow = null;
let activeProductIndex = 0;
let productMenu = null;
let editingOrderId = null;
let editingOrderRecord = null;
let orderDetailsRequest = 0;
let dcrFarms = [];
let dcrRegions = [];
let dcrReportId = null;
let dcrEditingRecord = null;
let dcrKeptReceiptIds = [];
let dcrNewReceipts = [];
let dcrMonthlyReports = [];
let dashboardData = null;
let dashboardRequestId = 0;
let addressFieldCounter = 0;
let addressCardCounter = 0;
let orderFarmRequestId = 0;
let selectedOrderFarm = null;
let currentUser = null;
let currentRepresentativeId = null;
let currentRepresentativeData = null;
let representativeProfileRequestId = 0;
let representativeTab = "overview";
let authLegacyMode = false;
const locationOptionsCache = new Map();
const addressRequestIds = new WeakMap();

const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[char]));

async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const payload = await response.json();
  if (!response.ok) {
    const error = new Error(payload.error || "The request could not be completed.");
    error.status = response.status;
    error.payload = payload;
    throw error;
  }
  return payload;
}

function showToast(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 3500);
}

function setPage(pageName) {
  const pageMap = {
    home: document.querySelector("#dashboard-page"),
    crm: document.querySelector("#crm-page"),
    dcr: document.querySelector("#dcr-page"),
    orders: document.querySelector("#order-page"),
    "master-orders": document.querySelector("#master-orders-page"),
    admin: document.querySelector("#admin-page"),
    representatives: document.querySelector("#representatives-page"),
    "representative-profile": document.querySelector("#representative-profile-page"),
    accounts: document.querySelector("#accounts-page"),
    claims: document.querySelector("#claims-page"),
  };
  Object.entries(pageMap).forEach(([key, element]) => {
    element.hidden = key !== pageName;
  });
  document.querySelectorAll(".nav-button").forEach((button) => {
    button.classList.toggle(
      "active",
      button.dataset.page === pageName ||
        (button.dataset.page === "representatives" && pageName === "representative-profile"),
    );
  });
  if (pageName === "home") {
    loadDashboard();
  }
  if (pageName === "orders") {
    loadProducts();
    loadFarmsForOrder();
  }
  if (pageName === "dcr") {
    loadDcrMonthlySummary();
  }
  if (pageName === "master-orders") {
    loadMasterOrders();
  }
  if (pageName === "admin") {
    loadAdminUsers();
  }
  if (pageName === "representatives") {
    loadAdminRepresentatives();
  }
  if (pageName === "representative-profile") {
    loadRepresentativeProfile();
  }
  if (pageName === "accounts") {
    loadAccountsData();
  }
  if (pageName === "claims") {
    loadClaims();
  }
}

document.querySelectorAll(".nav-button").forEach((button) => {
  button.addEventListener("click", () => setPage(button.dataset.page));
});
document.querySelector("#dashboard-place-order").addEventListener("click", startFreshOrder);
document.querySelector("#dashboard-empty-place-order").addEventListener("click", startFreshOrder);
document.querySelector("#dashboard-add-client").addEventListener("click", () => {
  setPage("crm");
  openForm();
});
document.querySelector("#dashboard-view-clients").addEventListener("click", () => {
  setPage("crm");
  loadDirectory();
});
document.querySelector("#dashboard-open-master-orders").addEventListener("click", () => {
  setPage("master-orders");
});
document.querySelector("#dashboard-dcr-action").addEventListener("click", openDashboardDcrAction);

async function loadFarms(query = "", all = false) {
  const { farms } = await api(`/api/farms?q=${encodeURIComponent(query)}${all ? "&all=1" : ""}`);
  const rows = document.querySelector("#farm-rows");
  rows.replaceChildren();
  document.querySelector("#client-count").textContent = `${farms.length} ${farms.length === 1 ? "client" : "clients"}${query ? " matching your search" : " registered"}`;
  document.querySelector("#result-count").textContent = farms.length ? `Showing ${farms.length} of up to 500 records` : "";
  document.querySelector("#directory-empty").hidden = farms.length > 0;
  for (const farm of farms) {
    const row = document.createElement("tr");
    row.dataset.openFarm = farm.id;
    row.tabIndex = 0;
    row.setAttribute("aria-label", `Open profile for ${farm.farm_name}`);
    const location = [farm.locality, farm.city, farm.state].filter(Boolean).join(", ");
    row.innerHTML = `
      <td><button class="farm-link" type="button" data-open-farm="${escapeHtml(farm.id)}">${escapeHtml(farm.farm_name)}</button>
        ${farm.company_name ? `<span class="farm-company">${escapeHtml(farm.company_name)}</span>` : ""}
      </td>
      <td class="contact-cell">${escapeHtml(farm.primary_contact || "—")}${farm.primary_role ? `<small>${escapeHtml(farm.primary_role)}</small>` : ""}</td>
      <td class="location-cell">${escapeHtml(location || "—")}</td><td class="row-arrow">›</td>`;
    rows.append(row);
  }
}

async function loadDirectory() {
  try {
    await loadFarms(document.querySelector("#search-input").value);
  } catch (error) {
    showToast(error.message);
  }
}

function makePhoneRow(value = "") {
  const line = document.createElement("div");
  line.className = "phone-line";
  line.innerHTML = `<input class="phone-input" type="tel" inputmode="numeric" pattern="[0-9]{10}" maxlength="10" autocomplete="tel-national" placeholder="10-digit mobile number" value="${escapeHtml(value)}" aria-label="10-digit mobile number" title="Enter exactly 10 digits">
    <button class="remove-button" type="button" data-remove aria-label="Remove phone number">×</button>`;
  const phoneInput = line.querySelector(".phone-input");
  if (value) phoneInput.dataset.savedPhone = value;
  phoneInput.addEventListener("beforeinput", (event) => {
    if (!event.inputType.startsWith("insert") || event.data === null) return;
    const start = phoneInput.selectionStart ?? phoneInput.value.length;
    const end = phoneInput.selectionEnd ?? start;
    const next = phoneInput.value.slice(0, start) + event.data + phoneInput.value.slice(end);
    if (!/^[0-9]*$/.test(event.data) || next.length > 10) {
      event.preventDefault();
      phoneInput.setCustomValidity("Mobile numbers must contain no more than 10 digits.");
    }
  });
  phoneInput.addEventListener("paste", (event) => {
    const pasted = event.clipboardData?.getData("text") || "";
    const start = phoneInput.selectionStart ?? phoneInput.value.length;
    const end = phoneInput.selectionEnd ?? start;
    const next = phoneInput.value.slice(0, start) + pasted + phoneInput.value.slice(end);
    event.preventDefault();
    if (!/^[0-9]+$/.test(pasted) || next.length > 10) {
      phoneInput.setCustomValidity("Paste a mobile number containing no more than 10 digits.");
      phoneInput.reportValidity();
      return;
    }
    phoneInput.setRangeText(pasted, start, end, "end");
    phoneInput.dispatchEvent(new Event("input", { bubbles: true }));
  });
  phoneInput.addEventListener("input", () => {
    const digits = phoneInput.value.replace(/[^0-9]/g, "").slice(0, 10);
    if (phoneInput.value !== digits) phoneInput.value = digits;
    phoneInput.setCustomValidity(
      digits.length === 10 || phoneInput.value === phoneInput.dataset.savedPhone
        ? ""
        : "Enter exactly 10 digits for this mobile number.",
    );
  });
  line.querySelector("[data-remove]").addEventListener("click", () => {
    const stack = line.parentElement;
    line.remove();
    if (!stack.querySelector(".phone-line")) stack.append(makePhoneRow());
  });
  return line;
}

function makeContactCard(kind, data = {}) {
  const card = document.createElement("div");
  card.className = "contact-card";
  card.innerHTML = `
    <div class="contact-fields">
      <label class="field">Full Name<input data-name maxlength="120" placeholder="Contact full name" value="${escapeHtml(data.full_name)}"></label>
      ${kind === "in-charge" ? `<label class="field">Role / Designation<input data-role maxlength="100" placeholder="Owner, Manager…" value="${escapeHtml(data.role)}"></label>` : ""}
      <div class="field phone-stack"><span>Phone Number(s) <b>*</b></span><div class="phone-lines"></div><button class="inline-add" type="button" data-add-phone>＋ Add Phone Number</button></div>
      <button class="remove-button contact-remove" type="button" data-remove-contact aria-label="Remove contact">×</button>
    </div>`;
  const phoneLines = card.querySelector(".phone-lines");
  const phones = Array.isArray(data.phone_numbers) && data.phone_numbers.length ? data.phone_numbers : [""];
  phones.forEach((phone) => phoneLines.append(makePhoneRow(phone)));
  card.querySelector("[data-add-phone]").addEventListener("click", () => phoneLines.append(makePhoneRow()));
  card.querySelector("[data-remove-contact]").addEventListener("click", () => card.remove());
  return card;
}

function readAddressFields(container) {
  const address = {};
  container.querySelectorAll("[data-address-field]").forEach((input) => {
    address[input.dataset.addressField] = input.value.trim();
  });
  return address;
}

function locationCacheKey(resource, params) {
  return `${resource}:${new URLSearchParams(params).toString()}`;
}

async function getLocationOptions(resource, params = {}) {
  const key = locationCacheKey(resource, params);
  if (!locationOptionsCache.has(key)) {
    const query = new URLSearchParams(params);
    locationOptionsCache.set(key, api(`/api/locations/${resource}?${query}`));
  }
  try {
    const result = await locationOptionsCache.get(key);
    return result.options;
  } catch (error) {
    locationOptionsCache.delete(key);
    throw error;
  }
}

function nextAddressRequest(container) {
  const requestId = (addressRequestIds.get(container) || 0) + 1;
  addressRequestIds.set(container, requestId);
  return requestId;
}

function isCurrentAddressRequest(container, requestId) {
  return addressRequestIds.get(container) === requestId;
}

function setLocationOptions(container, field, options) {
  const input = container.querySelector(`[data-address-field="${field}"]`);
  const list = document.getElementById(input.getAttribute("list"));
  list.replaceChildren(...options.map((option) => {
    const item = document.createElement("option");
    item.value = option.pin_code ? `${option.name} (${option.pin_code})` : option.name;
    item.dataset.name = option.name;
    if (option.code) item.dataset.code = option.code;
    if (option.pin_code) item.dataset.pinCode = option.pin_code;
    return item;
  }));
}

function findLocationOption(container, field, value) {
  const input = container.querySelector(`[data-address-field="${field}"]`);
  const list = document.getElementById(input.getAttribute("list"));
  return [...list.options].find((option) =>
    option.value.toLocaleLowerCase() === value.trim().toLocaleLowerCase()
      || option.dataset.name?.toLocaleLowerCase() === value.trim().toLocaleLowerCase());
}

function clearLocationField(container, field) {
  const input = container.querySelector(`[data-address-field="${field}"]`);
  input.value = "";
  const list = document.getElementById(input.getAttribute("list"));
  list.replaceChildren();
}

async function hydrateAddressFields(container, values = {}) {
  const requestId = nextAddressRequest(container);
  const countries = await getLocationOptions("countries");
  if (!isCurrentAddressRequest(container, requestId)) return;
  setLocationOptions(container, "country", countries);
  const countryInput = container.querySelector('[data-address-field="country"]');
  const countryValue = values.country || countryInput.value || "India";
  const selectedCountry = findLocationOption(container, "country", countryValue)
    || countries.find((country) => country.code.toLocaleLowerCase() === countryValue.toLocaleLowerCase());
  if (selectedCountry && !findLocationOption(container, "country", countryValue)) {
    countryInput.value = selectedCountry.name;
  } else {
    countryInput.value = countryValue;
  }
  const countryCode = selectedCountry?.dataset?.code || selectedCountry?.code || "";

  if (countryCode) {
    const states = await getLocationOptions("states", { country: countryCode });
    if (!isCurrentAddressRequest(container, requestId)) return;
    setLocationOptions(container, "state", states);
    container.querySelector('[data-address-field="state"]').value = values.state || "";
    const selectedState = findLocationOption(container, "state", values.state || "");
    if (selectedState) {
      const districts = await getLocationOptions("districts", {
        country: countryCode,
        state: selectedState.dataset.code,
      });
      if (!isCurrentAddressRequest(container, requestId)) return;
      setLocationOptions(container, "district", districts);
      container.querySelector('[data-address-field="district"]').value = values.district || "";
      const selectedDistrict = findLocationOption(container, "district", values.district || "");
      if (selectedDistrict) {
        const cities = await getLocationOptions("cities", {
          country: countryCode,
          state: selectedState.dataset.code,
          district: selectedDistrict.dataset.code,
        });
        if (!isCurrentAddressRequest(container, requestId)) return;
        setLocationOptions(container, "city", cities);
        container.querySelector('[data-address-field="city"]').value = values.city || "";
        const selectedCity = findLocationOption(container, "city", values.city || "");
        if (selectedCity) {
          const localities = await getLocationOptions("localities", {
            country: countryCode,
            state: selectedState.dataset.code,
            district: selectedDistrict.dataset.code,
            city: selectedCity.value,
          });
          if (!isCurrentAddressRequest(container, requestId)) return;
          setLocationOptions(container, "locality", localities);
        }
      }
    }
  }
  for (const [field] of addressFields) {
    const input = container.querySelector(`[data-address-field="${field}"]`);
    if (!["country", "state", "district", "city"].includes(field)) {
      input.value = values[field] || "";
    }
  }
}

function addressLocationChanged(container, field) {
  const requestId = nextAddressRequest(container);
  const countryInput = container.querySelector('[data-address-field="country"]');
  const countryOption = findLocationOption(container, "country", countryInput.value);
  const countryCode = countryOption?.dataset.code || "";
  clearLocationField(container, "locality");
  container.querySelector('[data-address-field="pin_code"]').value = "";
  if (field === "country") {
    for (const dependent of ["state", "district", "city"]) clearLocationField(container, dependent);
  } else if (field === "state") {
    for (const dependent of ["district", "city"]) clearLocationField(container, dependent);
  } else if (field === "district") {
    clearLocationField(container, "city");
  }

  const stateInput = container.querySelector('[data-address-field="state"]');
  const stateCode = findLocationOption(container, "state", stateInput.value)?.dataset.code || "";
  const districtInput = container.querySelector('[data-address-field="district"]');
  const districtCode = findLocationOption(container, "district", districtInput.value)?.dataset.code || "";
  const loadOptions = async () => {
    if (field === "country" && countryCode) {
      const states = await getLocationOptions("states", { country: countryCode });
      if (!isCurrentAddressRequest(container, requestId)) return;
      setLocationOptions(container, "state", states);
    }
    if (field === "state" && countryCode && stateCode) {
      const districts = await getLocationOptions("districts", {
        country: countryCode,
        state: stateCode,
      });
      if (!isCurrentAddressRequest(container, requestId)) return;
      setLocationOptions(container, "district", districts);
    }
    if (field === "district" && countryCode && stateCode && districtCode) {
      const cities = await getLocationOptions("cities", {
        country: countryCode,
        state: stateCode,
        district: districtCode,
      });
      if (!isCurrentAddressRequest(container, requestId)) return;
      setLocationOptions(container, "city", cities);
    }
    if (field === "city" && countryCode && stateCode && districtCode) {
      const localities = await getLocationOptions("localities", {
        country: countryCode,
        state: stateCode,
        district: districtCode,
        city: container.querySelector('[data-address-field="city"]').value,
      });
      if (!isCurrentAddressRequest(container, requestId)) return;
      setLocationOptions(container, "locality", localities);
    }
  };
  loadOptions().catch((error) => showToast(error.message));
}

function makeAddressFields(values = {}) {
  const container = document.createElement("div");
  container.className = "address-fields";
  const prefix = `address-${++addressFieldCounter}`;
  container.innerHTML = addressFields.map(([key, label]) => {
    const searchable = ["country", "state", "district", "city", "locality"].includes(key);
    const listId = `${prefix}-${key}-options`;
    return `<label class="field">${label}${key === "pin_code" ? ` <small>6 DIGITS FOR INDIA</small>` : ""}
      <input data-address-field="${key}" ${searchable ? `list="${listId}" autocomplete="off"` : ""}
        maxlength="${key === "pin_code" ? 12 : 120}" ${key === "pin_code" ? 'inputmode="numeric"' : ""}
        value="${escapeHtml(values[key] || (key === "country" ? "India" : ""))}" placeholder="${key === "address_line_1" ? "House / building and street address" : key === "locality" ? "Select or type a locality" : key === "pin_code" ? "e.g. 110001" : ""}">
      ${searchable ? `<datalist id="${listId}"></datalist>` : ""}</label>`;
  }).join("");
  container.querySelectorAll("[data-address-field]").forEach((input) => {
    if (["country", "state", "district", "city"].includes(input.dataset.addressField)) {
      input.addEventListener("change", () => addressLocationChanged(container, input.dataset.addressField));
    }
    if (input.dataset.addressField === "locality") {
      input.addEventListener("change", () => {
        const option = findLocationOption(container, "locality", input.value);
        if (option) input.value = option.dataset.name;
        if (option?.dataset.pinCode) {
          container.querySelector('[data-address-field="pin_code"]').value = option.dataset.pinCode;
        }
      });
    }
  });
  hydrateAddressFields(container, values).catch((error) => showToast(error.message));
  return container;
}

function makeAddressCard(type, data = {}) {
  const card = document.createElement("div");
  card.className = "address-card";
  card.dataset.addressType = type;
  card.dataset.addressCardId = `address-card-${++addressCardCounter}`;
  const title = type === "billing" ? "Billing Address" : "Delivery Address";
  card.innerHTML = `<div class="address-heading"><strong>${title}</strong><button class="remove-button" type="button" data-remove-address aria-label="Remove address">×</button></div>
    <label class="same-checkbox"><input type="checkbox" data-same ${type === "billing" ? (data.same_as_farm ? "checked" : "") : (data.same_as_billing ? "checked" : "")}> ${type === "billing" ? "Same as Farm Address" : "Same as Billing Address"}</label>
    ${type === "delivery" ? `<label class="field billing-source-field" data-billing-source-wrap>Copy address from billing location<select data-billing-source></select></label>` : ""}
    <label class="field">Address Name / Location<input data-label maxlength="100" placeholder="e.g. Head Office" value="${escapeHtml(data.label)}"></label>
    <div class="address-editable"></div>
    <div class="address-contacts"><div class="subheading">Contact Persons</div><div class="address-contact-list repeat-list"></div>
      <button class="text-button" type="button" data-add-address-contact>＋ Add Contact Person</button></div>`;
  const editable = card.querySelector(".address-editable");
  editable.append(makeAddressFields(data));
  if (type === "delivery") {
    card.dataset.billingAddressPosition = Number.isInteger(data.billing_address_position)
      ? String(data.billing_address_position)
      : "0";
  }
  if (Array.isArray(data.contacts)) data.contacts.forEach((contact) => card.querySelector(".address-contact-list").append(makeContactCard("address", contact)));
  card.querySelector("[data-remove-address]").addEventListener("click", () => {
    card.remove();
    syncBillingAddressSelectors();
    syncAddressCopies();
  });
  card.querySelector("[data-add-address-contact]").addEventListener("click", () => {
    card.querySelector(".address-contact-list").append(makeContactCard("address"));
  });
  card.querySelector("[data-label]").addEventListener("input", syncBillingAddressSelectors);
  const same = card.querySelector("[data-same]");
  const setAddressMode = () => {
    syncAddressCopies();
  };
  same.addEventListener("change", setAddressMode);
  card.querySelector("[data-billing-source]")?.addEventListener("change", syncAddressCopies);
  editable.addEventListener("input", syncAddressCopies);
  return card;
}

function syncBillingAddressSelectors() {
  const billingCards = [...document.querySelectorAll("#billing-list .address-card")];
  document.querySelectorAll("#delivery-list .address-card").forEach((deliveryCard) => {
    const select = deliveryCard.querySelector("[data-billing-source]");
    if (!select) return;
    const previousValue = select.value;
    select.replaceChildren(...billingCards.map((billingCard, index) => {
      const option = new Option(
        billingCard.querySelector("[data-label]").value.trim() || `Billing Address ${index + 1}`,
        billingCard.dataset.addressCardId,
      );
      option.dataset.position = String(index);
      return option;
    }));
    if (billingCards.some((billingCard) => billingCard.dataset.addressCardId === previousValue)) {
      select.value = previousValue;
    } else {
      const position = Math.min(
        Number(deliveryCard.dataset.billingAddressPosition || 0),
        Math.max(0, billingCards.length - 1),
      );
      select.value = billingCards[position]?.dataset.addressCardId || "";
    }
    select.disabled = billingCards.length === 0;
    const sameCheckbox = deliveryCard.querySelector("[data-same]");
    sameCheckbox.disabled = billingCards.length === 0;
    if (!billingCards.length) sameCheckbox.checked = false;
  });
}

function getCopiedAddress(card) {
  if (card.dataset.addressType === "billing") {
    return readAddressFields(document.querySelector("[data-primary-address]"));
  }
  const sourceId = card.querySelector("[data-billing-source]")?.value;
  const sourceCard = [...document.querySelectorAll("#billing-list .address-card")]
    .find((billingCard) => billingCard.dataset.addressCardId === sourceId);
  if (!sourceCard) return null;
  const billingSameAsFarm = sourceCard.querySelector("[data-same]").checked;
  return billingSameAsFarm
    ? readAddressFields(document.querySelector("[data-primary-address]"))
    : readAddressFields(sourceCard.querySelector(".address-editable"));
}

function syncAddressCard(card) {
  const same = card.querySelector("[data-same]");
  const editable = card.querySelector(".address-editable");
  const isCopied = same.checked;
  if (isCopied) {
    const copiedAddress = getCopiedAddress(card);
    if (copiedAddress) {
      editable.querySelectorAll("[data-address-field]").forEach((input) => {
        input.value = copiedAddress[input.dataset.addressField] || "";
      });
    }
  }
  editable.hidden = isCopied;
  editable.querySelectorAll("input").forEach((input) => { input.disabled = isCopied; });
  const sourceWrap = card.querySelector("[data-billing-source-wrap]");
  if (sourceWrap) sourceWrap.hidden = !isCopied;
}

function syncAddressCopies() {
  document.querySelectorAll("#billing-list .address-card").forEach(syncAddressCard);
  document.querySelectorAll("#delivery-list .address-card").forEach(syncAddressCard);
}

function renderCategories(values = {}) {
  const container = document.querySelector("#category-list");
  container.replaceChildren();
  for (const category of categories) {
    const card = document.createElement("div");
    const selected = Object.hasOwn(values, category);
    card.className = "category-option";
    card.innerHTML = `<label class="category-check"><input type="checkbox" data-category-check ${selected ? "checked" : ""}> ${category}</label>
      <input class="category-quantity" type="number" min="0" step="1" inputmode="numeric" placeholder="Capacity" aria-label="${category} quantity" value="${selected ? escapeHtml(values[category]) : ""}" ${selected ? "" : "disabled"}>`;
    const checkbox = card.querySelector("[data-category-check]");
    const quantity = card.querySelector(".category-quantity");
    checkbox.addEventListener("change", () => {
      quantity.disabled = !checkbox.checked;
      if (!checkbox.checked) quantity.value = "";
    });
    container.append(card);
  }
}

function addAddress(type, data = {}) {
  const list = document.querySelector(type === "billing" ? "#billing-list" : "#delivery-list");
  list.append(makeAddressCard(type, data));
  syncBillingAddressSelectors();
  syncAddressCopies();
}

function fillAddress(container, address = {}) {
  container.querySelectorAll("[data-address-field]").forEach((input) => {
    input.value = address[input.dataset.addressField] || "";
  });
  hydrateAddressFields(container, address).catch((error) => showToast(error.message));
}

function clearForm() {
  farmForm.reset();
  formError.hidden = true;
  formError.textContent = "";
  document.querySelector("#in-charge-list").replaceChildren(makeContactCard("in-charge"));
  document.querySelector("#billing-list").replaceChildren();
  document.querySelector("#delivery-list").replaceChildren();
  renderCategories();
  fillAddress(document.querySelector("[data-primary-address]"));
  editingFarmId = null;
  document.querySelector("#form-title").textContent = "Register New Farm";
  document.querySelector("#save-button").textContent = "Save Client";
}

function openForm(farm = null) {
  clearForm();
  if (farm) {
    editingFarmId = farm.id;
    document.querySelector("#form-title").textContent = "Edit Farm Details";
    document.querySelector("#save-button").textContent = "Save Changes";
    farmForm.elements.farm_name.value = farm.farm_name;
    farmForm.elements.company_name.value = farm.company_name;
    fillAddress(document.querySelector("[data-primary-address]"), farm.farm_address);
    document.querySelector("#in-charge-list").replaceChildren();
    farm.in_charges.forEach((contact) => document.querySelector("#in-charge-list").append(makeContactCard("in-charge", contact)));
    renderCategories(farm.categories);
    farm.billing_addresses.forEach((address) => addAddress("billing", address));
    farm.delivery_addresses.forEach((address) => addAddress("delivery", address));
  }
  profileOverlay.hidden = true;
  formOverlay.hidden = false;
  document.querySelector("#farm-form input[name=farm_name]").focus();
}

function collectContacts(container) {
  return [...container.querySelectorAll(".contact-card")].map((card) => ({
    full_name: card.querySelector("[data-name]").value.trim(),
    role: card.querySelector("[data-role]")?.value.trim() || "",
    phone_numbers: [...card.querySelectorAll(".phone-input")].map((input) => input.value.trim()).filter(Boolean),
  })).filter((contact) => contact.full_name || contact.role || contact.phone_numbers.length);
}

function collectAddressCards(type) {
  const list = document.querySelector(type === "billing" ? "#billing-list" : "#delivery-list");
  return [...list.querySelectorAll(".address-card")].map((card) => {
    const same = card.querySelector("[data-same]").checked;
    const isBilling = type === "billing";
    const address = same
      ? getCopiedAddress(card) || readAddressFields(card.querySelector(".address-editable"))
      : readAddressFields(card.querySelector(".address-editable"));
    const sourceSelector = card.querySelector("[data-billing-source]");
    return {
      ...address,
      label: card.querySelector("[data-label]").value.trim(),
      same_as_farm: isBilling ? same : false,
      same_as_billing: !isBilling && same,
      billing_address_position: sourceSelector?.selectedOptions[0]
        ? Number(sourceSelector.selectedOptions[0].dataset.position)
        : null,
      contacts: collectContacts(card.querySelector(".address-contact-list")),
    };
  });
}

function collectFormData() {
  const categoriesData = {};
  for (const [index, card] of [...document.querySelectorAll(".category-option")].entries()) {
    const checkbox = card.querySelector("[data-category-check]");
    const quantity = card.querySelector(".category-quantity").value;
    if (checkbox.checked && quantity !== "") categoriesData[categories[index]] = Number(quantity);
  }
  const farmAddress = readAddressFields(document.querySelector("[data-primary-address]"));
  return {
    farm_name: farmForm.elements.farm_name.value.trim(),
    company_name: farmForm.elements.company_name.value.trim(),
    farm_address: farmAddress,
    in_charges: collectContacts(document.querySelector("#in-charge-list")),
    categories: categoriesData,
    billing_addresses: collectAddressCards("billing"),
    delivery_addresses: collectAddressCards("delivery"),
  };
}

function validateContactPhones(root) {
  for (const card of root.querySelectorAll(".contact-card")) {
    const name = card.querySelector("[data-name]").value.trim();
    const role = card.querySelector("[data-role]")?.value.trim() || "";
    const inputs = [...card.querySelectorAll(".phone-input")];
    const values = inputs.map((input) => input.value.trim()).filter(Boolean);
    if (!name && !role && !values.length) continue;
    if (!values.length) {
      showFormError("Add a 10-digit mobile number for each contact.");
      card.querySelector(".phone-input")?.focus();
      return false;
    }
    for (const input of inputs) {
      const value = input.value.trim();
      if (!value) continue;
      const valid = /^[0-9]{10}$/.test(value) || value === input.dataset.savedPhone;
      input.setCustomValidity(valid ? "" : "Enter exactly 10 digits for this mobile number.");
      if (!valid) {
        input.reportValidity();
        input.focus();
        showFormError("Each mobile number must contain exactly 10 digits.");
        return false;
      }
    }
  }
  return true;
}

async function saveFarm(event) {
  event.preventDefault();
  formError.hidden = true;
  formError.textContent = "";
  const payload = collectFormData();
  if (!validateContactPhones(farmForm)) return;
  if (!payload.farm_name) {
    showFormError("Farm Name is required.");
    farmForm.elements.farm_name.focus();
    return;
  }
  const selectedCategoryWithoutQuantity = [...document.querySelectorAll(".category-option")].some((card) =>
    card.querySelector("[data-category-check]").checked && card.querySelector(".category-quantity").value === "");
  if (selectedCategoryWithoutQuantity) {
    showFormError("Enter a quantity for each selected farm category.");
    return;
  }
  const button = document.querySelector("#save-button");
  button.disabled = true;
  button.textContent = "Saving…";
  try {
    const method = editingFarmId ? "PUT" : "POST";
    const url = editingFarmId ? `/api/farms/${encodeURIComponent(editingFarmId)}` : "/api/farms";
    const response = await api(url, { method, body: JSON.stringify(payload) });
    formOverlay.hidden = true;
    await loadFarms(document.querySelector("#search-input").value);
    await loadFarmsForOrder();
    showToast(editingFarmId ? "Farm details updated." : "Farm registered successfully.");
    if (response.farm) {
      const currentPage = document.querySelector(".nav-button.active")?.dataset.page;
      if (currentPage === "orders") {
        const farmSelect = document.querySelector("#farm-select");
        farmSelect.value = response.farm.id;
        await selectFarmForOrder(response.farm.id);
      }
    }
    if (currentFarmId === response.farm.id) await openProfile(response.farm.id);
  } catch (error) {
    showFormError(error.message);
  } finally {
    button.disabled = false;
    button.textContent = editingFarmId ? "Save Changes" : "Save Client";
  }
}

function showFormError(message) {
  formError.textContent = message;
  formError.hidden = false;
  formError.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function formatAddress(address) {
  return [
    address.address_line_1 || address.street,
    address.address_line_2 || address.site_number,
    address.landmark,
    address.locality,
    address.city,
    address.district,
    address.state,
    address.country,
    address.pin_code,
  ].filter(Boolean).join(", ");
}

function profileContact(contact, extra = "") {
  const phones = contact.phone_numbers?.length ? contact.phone_numbers.map(escapeHtml).join(" · ") : "No phone number";
  return `<div class="profile-contact"><strong>${escapeHtml(contact.full_name)}</strong>${extra ? ` <small>· ${escapeHtml(extra)}</small>` : ""}
    <p>${phones}</p></div>`;
}

function renderAddressGroup(title, addresses) {
  const entries = (addresses || []).map((address, index) => `<div class="profile-address">
    <strong>${escapeHtml(address.label || `${title} ${index + 1}`)}</strong>${address.same_as_farm ? ` <small>· Same as farm address</small>` : ""}
    <p>${escapeHtml(formatAddress(address) || "Address not provided")}</p>
    ${(address.contacts || []).length ? address.contacts.map((contact) => profileContact(contact)).join("") : `<p>No contact persons added.</p>`}
  </div>`).join("");
  return `<section class="profile-section"><h3>${title}</h3>${entries || `<div class="profile-empty">No ${title.toLowerCase()} have been added.</div>`}</section>`;
}

async function openProfile(farmId) {
  try {
    const [{ farm }, { orders }] = await Promise.all([
      api(`/api/farms/${encodeURIComponent(farmId)}`),
      api(`/api/farms/${encodeURIComponent(farmId)}/orders`),
    ]);
    currentFarmId = farm.id;
    const farmAddress = farm.farm_address || {};
    const inCharges = farm.in_charges || [];
    const farmCategories = farm.categories || {};
    document.querySelector("#profile-title").textContent = farm.farm_name;
    document.querySelector("#profile-subtitle").textContent = farm.company_name || "Farm client profile";
    document.querySelector("#profile-content").innerHTML = `
      <section class="profile-section"><h3>Basic Information</h3><div class="profile-grid">
        <div><span class="profile-label">Farm Name</span><div class="profile-value">${escapeHtml(farm.farm_name)}</div></div>
        <div><span class="profile-label">Company Name</span><div class="profile-value">${escapeHtml(farm.company_name || "—")}</div></div>
        <div><span class="profile-label">Farm Area</span><div class="profile-value">${escapeHtml([farmAddress.locality, farmAddress.city, farmAddress.state].filter(Boolean).join(", ") || "—")}</div></div>
        <div><span class="profile-label">Client ID</span><div class="profile-value">${escapeHtml(farm.id)}</div></div>
      </div></section>
      <section class="profile-section"><h3>Farm Creator & Ownership</h3><div class="profile-grid">
        <div><span class="profile-label">Created By</span><div class="profile-value">${escapeHtml(farm.creator_name || "Not Recorded")}${farm.creator_employee_id ? ` · ${escapeHtml(farm.creator_employee_id)}` : ""}</div></div>
        <div><span class="profile-label">Date Created</span><div class="profile-value">${escapeHtml(farm.created_at || "—")}</div></div>
        <div><span class="profile-label">Last Updated By</span><div class="profile-value">${escapeHtml(farm.last_updated_by_name || "Not Recorded")}</div></div>
        <div><span class="profile-label">Last Updated</span><div class="profile-value">${escapeHtml(farm.updated_at || "—")}</div></div>
        <div><span class="profile-label">Assigned Representative</span><div class="profile-value">${(farm.assigned_representatives || []).length ? farm.assigned_representatives.map((item)=>escapeHtml(item.full_name)).join(", ") : "—"}</div></div>
      </div></section>
      <section class="profile-section"><h3>Primary Farm Address</h3><div class="profile-value">${escapeHtml(formatAddress(farmAddress) || "Address not provided")}</div></section>
      <section class="profile-section"><h3>In-Charges &amp; Contacts</h3>${inCharges.length ? inCharges.map((contact, index) => profileContact(contact, index === 0 ? `${contact.role || "Contact"} · Primary contact` : contact.role)).join("") : `<div class="profile-empty">No in-charges have been added.</div>`}</section>
      <section class="profile-section"><h3>Categories &amp; Capacities</h3>${Object.entries(farmCategories).length ? Object.entries(farmCategories).map(([name, quantity]) => `<span class="profile-pill">${escapeHtml(name)} · ${escapeHtml(quantity)}</span>`).join("") : `<div class="profile-empty">No categories have been registered.</div>`}</section>
      ${renderAddressGroup("Billing Addresses", farm.billing_addresses)}
      ${renderAddressGroup("Delivery Addresses", farm.delivery_addresses)}
      <section class="profile-section"><h3>Farm Visit History</h3>${(farm.visit_history || []).length ? farm.visit_history.map((visit)=>`
        <div class="order-card">
          <strong>${escapeHtml(visit.visitor_name)}</strong>
          <span>${escapeHtml(visit.visit_date || "—")}</span>
          <span>${escapeHtml(visit.products_discussed || "—")}</span>
          <span>${escapeHtml(visit.distance_km)} km · ${formatCurrency(visit.travel_expense)}</span>
          <span>${escapeHtml(visit.notes || "—")}</span>
        </div>`).join("") : `<div class="profile-empty">No visits are recorded for this farm.</div>`}</section>
      <section class="profile-section"><h3>Orders Placed by This Farm</h3>${orders.length ? orders.map((order) => `<div class="order-card">
        <strong>${escapeHtml(order.order_number || order.id)}</strong>
        <span>${escapeHtml(order.order_date || "Date not provided")}</span>
        <span>Placed by: ${escapeHtml(order.creator_name || "Not Recorded")}${order.creator_employee_id ? ` · ${escapeHtml(order.creator_employee_id)}` : ""}</span>
        <span>${escapeHtml(order.products || "—")}</span>
        <strong>${escapeHtml(order.total_price || "—")}</strong>
        <span class="order-status">${escapeHtml(order.status || "Unknown status")}</span>
        <button class="order-view-button" type="button" data-view-order="${escapeHtml(order.id)}">View Order</button>
      </div>`).join("") : `<div class="profile-empty">No orders are linked to this farm yet.</div>`}</section>`;
    document.querySelector("#edit-farm-button").onclick = () => openForm(farm);
    profileOverlay.hidden = false;
  } catch (error) {
    showToast(error.message);
  }
}

function renderOrderAddress(title, address) {
  if (!address || !Object.keys(address).length) {
    return `<section class="order-detail-section"><h3>${title}</h3><div class="profile-empty">No address snapshot saved.</div></section>`;
  }
  const contacts = address.contacts || [];
  return `<section class="order-detail-section">
    <h3>${title}</h3>
    <strong>${escapeHtml(address.label || title)}</strong>${address.same_as_farm ? ` <small>· Same as farm address</small>` : ""}
    <p>${escapeHtml(formatAddress(address) || "Address not provided")}</p>
    ${contacts.length ? contacts.map((contact) => profileContact(contact)).join("") : `<div class="profile-empty">No contact details were saved with this address.</div>`}
  </section>`;
}

function renderOrderDetails(order, farm) {
  const items = order.items || [];
  const attachments = order.attachments || [];
  const statusHistory = order.status_history || [];
  const farmAddress = farm?.farm_address || {};
  const attachmentRows = attachments.map((attachment) => {
    const base = `/api/orders/${encodeURIComponent(order.id)}/attachments/${encodeURIComponent(attachment.id)}`;
    return `<li><span>${escapeHtml(attachment.filename)}</span>
      <a href="${escapeHtml(base)}" target="_blank" rel="noopener">View</a>
      <a href="${escapeHtml(`${base}?download=1`)}">Download</a></li>`;
  }).join("");
  return `
    <section class="order-detail-section">
      <h3>Order Information</h3>
      <div class="order-detail-grid">
        <div><span class="profile-label">Order Number</span><div class="profile-value">${escapeHtml(order.order_number || order.id)}</div></div>
        <div><span class="profile-label">Order Date</span><div class="profile-value">${escapeHtml(order.order_date || "—")}</div></div>
        <div><span class="profile-label">Status</span><div class="profile-value">${escapeHtml(order.workflow_status || order.status || "Unknown")}</div></div>
        <div><span class="profile-label">Last Updated</span><div class="profile-value">${escapeHtml(order.status_updated_at || "—")}</div></div>
        <div><span class="profile-label">Farm</span><div class="profile-value">${escapeHtml(order.farm_name || farm?.farm_name || "Farm not available")}</div></div>
      </div>
    </section>
    <section class="order-detail-section">
      <h3>Order Created By</h3>
      <div class="order-detail-grid">
        <div><span class="profile-label">Sales Representative</span><div class="profile-value">${escapeHtml(order.creator_name || "Not Recorded")}</div></div>
        <div><span class="profile-label">Employee ID</span><div class="profile-value">${escapeHtml(order.creator_employee_id || "—")}</div></div>
        <div><span class="profile-label">Date and Time of Creation</span><div class="profile-value">${escapeHtml(order.created_at || "—")}</div></div>
      </div>
    </section>
    <section class="order-detail-section">
      <h3>Farm Details</h3>
      <div class="order-detail-grid">
        <div><span class="profile-label">Company</span><div class="profile-value">${escapeHtml(farm?.company_name || "—")}</div></div>
        <div><span class="profile-label">Farm Address</span><div class="profile-value">${escapeHtml(formatAddress(farmAddress) || "Address not available")}</div></div>
      </div>
      <div class="order-detail-subsection"><span class="profile-label">Farm Contacts</span>
        ${(farm?.in_charges || []).length
          ? farm.in_charges.map((contact) => profileContact(contact, contact.role)).join("")
          : `<div class="profile-empty">No farm contacts are available.</div>`}
      </div>
    </section>
    ${renderOrderAddress("Billing Address Snapshot", order.billing_address)}
    ${renderOrderAddress("Delivery Address Snapshot", order.delivery_address)}
    <section class="order-detail-section">
      <h3>Ordered Products</h3>
      ${items.length ? `<div class="table-wrap order-items-detail-wrap"><table class="items-table order-items-detail">
        <thead><tr><th>Product</th><th>Unit Price</th><th>Quantity</th><th>GST (%)</th><th>GST Amount</th><th>Total Cost</th></tr></thead>
        <tbody>${items.map((item) => `<tr>
          <td>${escapeHtml(item.product_name || "—")}</td>
          <td>${formatCurrency(item.unit_price)}</td>
          <td>${escapeHtml(item.quantity)}</td>
          <td>${escapeHtml(item.gst_percent)}%</td>
          <td>${formatCurrency(item.gst_amount)}</td>
          <td>${formatCurrency(item.total_cost)}</td>
        </tr>`).join("")}</tbody>
      </table></div>` : `<div class="profile-empty">No product lines are saved for this order.</div>`}
    </section>
    <section class="order-detail-section">
      <h3>Order Summary</h3>
      <div class="order-summary-detail">
        <div><span>Subtotal</span><strong>${formatCurrency(order.subtotal)}</strong></div>
        <div><span>Total GST</span><strong>${formatCurrency(order.total_gst)}</strong></div>
        <div><span>Discount Amount</span><strong>${formatCurrency(order.discount_amount)}</strong></div>
        <div class="grand-total"><span>Grand Total</span><strong>${formatCurrency(order.grand_total)}</strong></div>
      </div>
    </section>
    <section class="order-detail-section">
      <h3>Logistics</h3>
      <div class="order-detail-grid">
        <div><span class="profile-label">Preferred Transport</span><div class="profile-value">${escapeHtml(order.preferred_transport || "—")}</div></div>
        <div><span class="profile-label">Expected Delivery Date</span><div class="profile-value">${escapeHtml(order.expected_delivery_date || "—")}</div></div>
        <div class="order-detail-wide"><span class="profile-label">Notes</span><div class="profile-value">${escapeHtml(order.notes || "—")}</div></div>
      </div>
    </section>
    <section class="order-detail-section">
      <h3>Attached PO Files</h3>
      ${attachmentRows ? `<ul class="order-attachment-list">${attachmentRows}</ul>` : `<div class="profile-empty">No PO files attached.</div>`}
    </section>
    <section class="order-detail-section">
      <h3>Order Status History</h3>
      ${statusHistory.length ? statusHistory.map((entry) => `
        <div class="profile-value" style="margin-bottom:8px">
          <strong>${escapeHtml(entry.previous_status)} → ${escapeHtml(entry.new_status)}</strong>
          <small>${escapeHtml(entry.updated_by_name || "Accounts")} · ${escapeHtml(entry.created_at)}</small>
          ${entry.remarks ? `<div>${escapeHtml(entry.remarks)}</div>` : ""}
        </div>`).join("") : `<div class="profile-empty">No status changes recorded.</div>`}
    </section>`;
}

async function openOrderDetails(orderId) {
  const requestId = ++orderDetailsRequest;
  document.querySelector("#order-title").textContent = "Loading Order…";
  document.querySelector("#order-detail-content").innerHTML = '<div class="profile-empty">Loading order details…</div>';
  document.querySelector("#edit-order-button").hidden = true;
  orderOverlay.hidden = false;
  try {
    const { order } = await api(`/api/orders/${encodeURIComponent(orderId)}`);
    let farm = null;
    if (order.farm_id) {
      try {
        ({ farm } = await api(`/api/farms/${encodeURIComponent(order.farm_id)}`));
      } catch (error) {
        showToast(`Farm details could not be loaded: ${error.message}`);
      }
    }
    if (requestId !== orderDetailsRequest) return;
    document.querySelector("#order-title").textContent = `Order Details · ${order.order_number || order.id}`;
    document.querySelector("#order-detail-content").innerHTML = renderOrderDetails(order, farm);
    const editButton = document.querySelector("#edit-order-button");
    editButton.hidden = order.status !== "draft" || currentUser?.role === "ADMIN";
    editButton.onclick = () => editDraftOrder({ ...order, farm });
  } catch (error) {
    if (requestId !== orderDetailsRequest) return;
    document.querySelector("#order-title").textContent = "Order Details";
    document.querySelector("#order-detail-content").innerHTML = `<div class="form-error">${escapeHtml(error.message)}</div>`;
    showToast(error.message);
  }
}

function editDraftOrder(order) {
  if (order.status !== "draft") {
    showToast("Only draft orders can be edited.");
    return;
  }
  editingOrderId = order.id;
  editingOrderRecord = order;
  orderOverlay.hidden = true;
  setPage("orders");
  document.querySelector("#order-date").value = order.order_date || "";
  document.querySelector("#order-number").value = order.order_number || "";
  document.querySelector("#preferred-transport").value = order.preferred_transport || "";
  document.querySelector("#expected-delivery-date").value = order.expected_delivery_date || "";
  document.querySelector("#order-notes").value = order.notes || "";
  document.querySelector("#discount-input").value = order.discount_amount || "0";
  document.querySelector("#same-as-billing").checked = order.delivery_address?.same_as_billing === true;
  document.querySelector("#order-items-body").replaceChildren();
  (order.items || []).forEach((item) => addProductRow(item));
  if (!order.items?.length) addProductRow();
  document.querySelector("#attachment-list").replaceChildren();
  (order.attachments || []).forEach((attachment) => {
    const item = document.createElement("li");
    item.dataset.attachmentId = attachment.id;
    item.textContent = attachment.filename;
    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.textContent = "Remove";
    removeButton.addEventListener("click", () => item.remove());
    item.appendChild(removeButton);
    document.querySelector("#attachment-list").append(item);
  });
  if (!order.farm_id) {
    document.querySelector("#farm-select").value = "";
    clearAddressDropdowns();
    return;
  }
  loadFarmsForOrder().then(async () => {
    const farmSelect = document.querySelector("#farm-select");
    farmSelect.value = order.farm_id;
    await selectFarmForOrder(order.farm_id);
    ["billing", "delivery"].forEach((kind) => {
      const snapshot = order[`${kind}_address`];
      const select = document.querySelector(`#${kind}-address-select`);
      if (!snapshot) return;
      if (kind === "delivery" && snapshot.same_as_billing) {
        document.querySelector("#same-as-billing").checked = true;
        select.value = "delivery:same-billing";
        return;
      }
      const savedAddresses = kind === "billing" ? (order.farm?.billing_addresses || []) : (order.farm?.delivery_addresses || []);
      const matchingIndex = savedAddresses.findIndex((address) =>
        address.label === snapshot.label && formatAddress(address) === formatAddress(snapshot));
      if (matchingIndex >= 0) {
        select.value = `${kind}:${matchingIndex}`;
      } else {
        const option = document.createElement("option");
        option.value = `snapshot:${kind}`;
        option.textContent = `Saved order address · ${snapshot.label || kind}`;
        select.append(option);
        select.value = option.value;
      }
    });
    renderOrderAddressPreviews(selectedOrderFarm);
  }).catch((error) => showOrderFormError(error.message));
}

function resolveOrderAddress(farm, kind, selection) {
  if (
    kind === "delivery"
    && (selection === "delivery:same-billing" || document.querySelector("#same-as-billing").checked)
  ) {
    const billing = resolveOrderAddress(farm, "billing", document.querySelector("#billing-address-select").value);
    return billing
      ? { ...billing, same_as_farm: false, same_as_billing: true, save_to_farm: false }
      : null;
  }
  if (!selection) return null;
  const [selectedKind, addressKey] = selection.split(":");
  if (kind === "billing" && selectedKind === "billing" && addressKey === "farm") {
    return {
      label: "Farm Address",
      ...farm.farm_address,
      same_as_farm: true,
      same_as_billing: false,
      contacts: [],
      save_to_farm: false,
    };
  }
  if (selectedKind === "snapshot" && addressKey === kind) {
    const snapshot = editingOrderRecord?.[`${kind}_address`];
    return snapshot ? { ...snapshot, save_to_farm: false } : null;
  }
  if (selectedKind !== kind) return null;
  const savedAddresses = farm[`${kind}_addresses`] || [];
  const address = savedAddresses[Number(addressKey)];
  return address ? { ...address, save_to_farm: false } : null;
}

function getAttachmentPayload() {
  const entries = [...document.querySelectorAll("#attachment-list li")];
  return {
    keep_attachment_ids: entries.map((item) => item.dataset.attachmentId).filter(Boolean),
    attachments: entries.filter((item) => !item.dataset.attachmentId).map((item) => ({
      filename: item.dataset.filename,
      content_base64: item.dataset.content,
      content_type: item.dataset.contentType,
    })),
  };
}

document.querySelector("#add-farm-button").addEventListener("click", () => openForm());
document.querySelector("#search-input").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadDirectory, 160);
});
document.querySelector("#farm-rows").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-open-farm]");
  if (row && !event.target.closest("[data-view-order]")) openProfile(row.dataset.openFarm);
});
document.querySelector("#farm-rows").addEventListener("keydown", (event) => {
  const row = event.target.closest("tr[data-open-farm]");
  if (row && event.target === row && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    openProfile(row.dataset.openFarm);
  }
});
document.querySelector("#profile-content").addEventListener("click", (event) => {
  const button = event.target.closest("[data-view-order]");
  if (!button) return;
  openOrderDetails(button.dataset.viewOrder);
});
document.querySelector("#in-charge-list").append(makeContactCard("in-charge"));
const primaryAddressFields = document.querySelector("[data-primary-address]");
primaryAddressFields.append(makeAddressFields());
primaryAddressFields.addEventListener("input", syncAddressCopies);
primaryAddressFields.addEventListener("change", syncAddressCopies);
renderCategories();
document.querySelectorAll("[data-add-contact]").forEach((button) => {
  button.addEventListener("click", () => document.querySelector("#in-charge-list").append(makeContactCard("in-charge")));
});
document.querySelectorAll("[data-add-address]").forEach((button) => {
  button.addEventListener("click", () => addAddress(button.dataset.addAddress));
});
document.querySelectorAll("[data-close-form]").forEach((button) => button.addEventListener("click", () => { formOverlay.hidden = true; }));
document.querySelectorAll("[data-close-profile]").forEach((button) => button.addEventListener("click", () => { profileOverlay.hidden = true; }));
document.querySelectorAll("[data-close-order]").forEach((button) => button.addEventListener("click", () => { orderOverlay.hidden = true; }));
document.querySelectorAll("[data-close-dcr]").forEach((button) => button.addEventListener("click", () => { dcrViewOverlay.hidden = true; }));
document.querySelector("#print-order-button").addEventListener("click", () => {
  document.body.classList.add("printing-order");
  window.print();
});
window.addEventListener("afterprint", () => document.body.classList.remove("printing-order"));
window.addEventListener("afterprint", () => document.body.classList.remove("printing-dcr"));
farmForm.addEventListener("submit", saveFarm);
document.querySelectorAll(".overlay").forEach((overlay) => overlay.addEventListener("click", (event) => {
  if (event.target === overlay) overlay.hidden = true;
}));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    formOverlay.hidden = true;
    profileOverlay.hidden = true;
    orderOverlay.hidden = true;
    dcrViewOverlay.hidden = true;
  }
});

async function loadProducts() {
  try {
    const { products } = await api("/api/products");
    productCatalog = products || [];
    productCatalogError = "";
    if (productMenu && !productMenu.hidden && activeProductInput) {
      renderProductMenu(activeProductInput.value);
      positionProductMenu();
    }
  } catch (error) {
    productCatalog = [];
    productCatalogError = error.message;
    showToast(error.message);
    if (productMenu && !productMenu.hidden && activeProductInput) {
      renderProductMenu(activeProductInput.value);
    }
  }
}

function formatCurrency(amount) {
  const value = Number(amount || 0);
  return `₹ ${value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatDashboardDate(isoDate, options = { day: "numeric", month: "long", year: "numeric" }) {
  const dateValue = new Date(`${isoDate}T00:00:00`);
  return Number.isNaN(dateValue.getTime()) ? isoDate : dateValue.toLocaleDateString("en-IN", options);
}

function renderDashboardDcr(data) {
  const completed = data.dcr.status === "completed";
  const banner = document.querySelector("#dashboard-dcr-banner");
  const today = formatDashboardDate(data.date).toLocaleUpperCase();
  banner.classList.toggle("completed", completed);
  banner.classList.toggle("pending", !completed);
  document.querySelector("#dashboard-dcr-heading").textContent =
    `DCR STATUS: ${completed ? "COMPLETED" : "PENDING"} FOR TODAY (${today})`;
  document.querySelector("#dashboard-dcr-description").textContent = completed
    ? "Your visit logs and expense claims have been successfully recorded."
    : "Please finalize today's farm visit logs and expense claims.";
  document.querySelector("#dashboard-dcr-action").textContent =
    completed ? "VIEW DCR SUMMARY →" : "FILL DCR NOW →";
}

function renderDashboardChart(months, currentDate) {
  const svg = document.querySelector("#dashboard-sales-chart");
  const width = 640;
  const height = 270;
  const padding = { top: 18, right: 20, bottom: 42, left: 75 };
  const chartHeight = height - padding.top - padding.bottom;
  const chartWidth = width - padding.left - padding.right;
  const values = months.map((month) => Number(month.amount || 0));
  const maxAmount = Math.max(...values, 0);
  const scaleMax = maxAmount > 0 ? maxAmount * 1.15 : 1;
  const ticks = [0, scaleMax / 2, scaleMax];
  const axis = ticks.map((amount) => {
    const y = padding.top + chartHeight - (amount / scaleMax) * chartHeight;
    return `<line x1="${padding.left}" y1="${y}" x2="${width - padding.right}" y2="${y}" class="chart-gridline"></line>
      <text x="${padding.left - 10}" y="${y + 4}" text-anchor="end" class="chart-axis-label">${escapeHtml(formatCompactCurrency(amount))}</text>`;
  }).join("");
  const bars = months.map((month, index) => {
    const amount = values[index];
    const slot = chartWidth / Math.max(months.length, 1);
    const barWidth = Math.min(92, slot * 0.48);
    const barHeight = (amount / scaleMax) * chartHeight;
    const x = padding.left + slot * index + (slot - barWidth) / 2;
    const y = padding.top + chartHeight - barHeight;
    const title = `${month.label} ${currentDate.slice(0, 4)}: ${formatCurrency(amount)}`;
    return `<g class="chart-bar-group">
      <title>${escapeHtml(title)}</title>
      <rect x="${x}" y="${y}" width="${barWidth}" height="${Math.max(barHeight, 0)}" rx="5" class="chart-bar"></rect>
      <text x="${x + barWidth / 2}" y="${height - 13}" text-anchor="middle" class="chart-month-label">${escapeHtml(month.label)}</text>
    </g>`;
  }).join("");
  svg.innerHTML = `${axis}${bars}`;
  const dateValue = new Date(`${currentDate}T00:00:00`);
  const quarter = Math.floor(dateValue.getMonth() / 3) + 1;
  document.querySelector("#dashboard-quarter-label").textContent =
    `Q${quarter} ${dateValue.getFullYear()}`;
}

function formatCompactCurrency(value) {
  if (value >= 10000000) return `₹${(value / 10000000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}Cr`;
  if (value >= 100000) return `₹${(value / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}L`;
  if (value >= 1000) return `₹${(value / 1000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}k`;
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

function renderDashboardSales(sales, today) {
  document.querySelector("#dashboard-monthly-sales").textContent =
    formatCurrency(sales.current_month);
  const comparison = document.querySelector("#dashboard-sales-comparison");
  comparison.classList.remove("positive", "negative", "neutral");
  if (sales.percent_change === null) {
    comparison.textContent = "No previous-month sales to compare";
    comparison.classList.add("neutral");
  } else {
    const change = Number(sales.percent_change);
    const rounded = `${change > 0 ? "+" : ""}${change.toLocaleString("en-IN", {
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    })}% from last month`;
    comparison.textContent = `${change > 0 ? "▲" : change < 0 ? "▼" : "•"} ${rounded}`;
    comparison.classList.add(change > 0 ? "positive" : change < 0 ? "negative" : "neutral");
  }
  renderDashboardChart(sales.quarter, today);
}

function renderDashboardOrders(orders) {
  const tbody = document.querySelector("#dashboard-recent-orders");
  const empty = document.querySelector("#dashboard-orders-empty");
  tbody.replaceChildren();
  empty.hidden = orders.length > 0;
  if (!orders.length) return;
  for (const order of orders) {
    const row = document.createElement("tr");
    row.innerHTML = `
      <td>${escapeHtml(formatDashboardDate(order.order_date, { day: "2-digit", month: "short", year: "numeric" }))}</td>
      <td>${escapeHtml(order.farm_name || "—")}</td>
      <td>${escapeHtml(order.products || "—")}</td>
      <td>${escapeHtml(Number(order.quantity || 0).toLocaleString("en-IN"))}</td>
      <td><strong>${escapeHtml(formatCurrency(order.grand_total))}</strong></td>`;
    tbody.append(row);
  }
}

async function loadDashboard() {
  const requestId = ++dashboardRequestId;
  try {
    const data = await api("/api/dashboard");
    if (requestId !== dashboardRequestId) return;
    dashboardData = data;
    const todayLabel = formatDashboardDate(data.date);
    document.querySelector("#dashboard-date").textContent = todayLabel;
    const representativeLabel = document.querySelector("#representative-label");
    representativeLabel.textContent = data.representative_id
      ? `Representative ID · ${data.representative_id}`
      : "No representative account configured · unassigned data";
    representativeLabel.title = representativeLabel.textContent;
    renderDashboardDcr(data);
    renderDashboardSales(data.sales, data.date);
    renderDashboardOrders(data.recent_orders);
  } catch (error) {
    if (requestId === dashboardRequestId) {
      showToast(`Dashboard data could not be loaded: ${error.message}`);
    }
  }
}

async function openDashboardDcrAction() {
  if (!dashboardData) return;
  if (dashboardData.dcr.status === "completed" && dashboardData.dcr.report_id) {
    setDcrTab("monthly");
    const [year, month] = dashboardData.date.split("-");
    document.querySelector("#dcr-year").value = year;
    document.querySelector("#dcr-month").value = String(Number(month));
    setPage("dcr");
    await loadDcrMonthlySummary();
    await openDcrReport(dashboardData.dcr.report_id);
    return;
  }
  if (!dcrReportId) resetDcrForm();
  document.querySelector("#dcr-date").value = dashboardData.date;
  setDcrTab("daily");
  setPage("dcr");
}

function startFreshOrder() {
  const form = document.querySelector("#order-form");
  form.reset();
  editingOrderId = null;
  editingOrderRecord = null;
  document.querySelector("#order-date").value = todayIsoDate();
  document.querySelector("#order-number").value = "Generated on save";
  document.querySelector("#farm-select").value = "";
  document.querySelector("#order-form-error").hidden = true;
  document.querySelector("#order-items-body").replaceChildren();
  addProductRow();
  document.querySelector("#discount-input").value = "0";
  document.querySelector("#attachment-list").replaceChildren();
  document.querySelector("#po-file-input").value = "";
  clearAddressDropdowns();
  computeOrderTotals();
  setPage("orders");
}

function getProductById(productId) {
  return productCatalog.find((product) => product.id === productId) || null;
}

function getProductByName(name) {
  const normalizedName = String(name || "").trim().toLocaleLowerCase();
  return productCatalog.find((product) => product.name.toLocaleLowerCase() === normalizedName) || null;
}

function getProductMenu() {
  if (productMenu) return productMenu;
  productMenu = document.createElement("div");
  productMenu.id = "product-dropdown-menu";
  productMenu.className = "product-dropdown-menu";
  productMenu.setAttribute("role", "listbox");
  productMenu.hidden = true;
  document.body.append(productMenu);
  productMenu.addEventListener("pointerdown", (event) => event.preventDefault());
  productMenu.addEventListener("click", (event) => {
    const option = event.target.closest("[data-product-id]");
    const product = option && getProductById(option.dataset.productId);
    if (!product || !activeProductInput || !activeProductRow) return;
    const input = activeProductInput;
    input.value = product.name;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    closeProductMenu();
    input.focus();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!event.target.closest(".product-combobox") && !productMenu.contains(event.target)) {
      closeProductMenu();
    }
  });
  window.addEventListener("resize", positionProductMenu);
  window.addEventListener("scroll", positionProductMenu, true);
  return productMenu;
}

function renderProductMenu(query = "") {
  const menu = getProductMenu();
  const normalizedQuery = query.trim().toLocaleLowerCase();
  const matches = productCatalog.filter((product) =>
    product.name.toLocaleLowerCase().includes(normalizedQuery));
  activeProductIndex = matches.length ? 0 : -1;
  menu.innerHTML = matches.length
    ? matches.map((product, index) => `
      <button class="product-dropdown-option${index === activeProductIndex ? " active" : ""}" type="button"
        role="option" aria-selected="${index === activeProductIndex}" id="product-option-${escapeHtml(product.id)}"
        data-product-id="${escapeHtml(product.id)}">${escapeHtml(product.name)}</button>`).join("")
    : `<div class="product-dropdown-empty">${productCatalog.length
      ? "No matching products"
      : productCatalogError
        ? "Product list could not be loaded. Reopen Place Order to retry."
        : "No available products. Ask an Admin to mark products Available."}</div>`;
  if (activeProductInput && activeProductIndex >= 0) {
    activeProductInput.setAttribute("aria-activedescendant", `product-option-${matches[activeProductIndex].id}`);
  } else {
    activeProductInput?.removeAttribute("aria-activedescendant");
  }
}

function positionProductMenu() {
  if (!productMenu || productMenu.hidden || !activeProductInput) return;
  const rect = activeProductInput.getBoundingClientRect();
  const desiredHeight = Math.min(productMenu.scrollHeight, 260);
  const spaceBelow = window.innerHeight - rect.bottom;
  const spaceAbove = Math.max(0, rect.top - 8);
  const openAbove = spaceBelow < desiredHeight && spaceAbove > 0 && spaceAbove > spaceBelow;
  const top = openAbove
    ? Math.max(8, rect.top - Math.min(desiredHeight, spaceAbove))
    : Math.min(window.innerHeight - desiredHeight - 8, rect.bottom);
  const left = Math.max(8, Math.min(rect.left, window.innerWidth - rect.width - 8));
  productMenu.style.top = `${Math.max(8, top)}px`;
  productMenu.style.left = `${left}px`;
  productMenu.style.width = `${rect.width}px`;
}

function openProductMenu(input, row, query = input.value) {
  activeProductInput = input;
  activeProductRow = row;
  renderProductMenu(query);
  const menu = getProductMenu();
  menu.hidden = false;
  input.setAttribute("aria-expanded", "true");
  positionProductMenu();
}

function closeProductMenu() {
  if (productMenu) productMenu.hidden = true;
  activeProductInput?.setAttribute("aria-expanded", "false");
  activeProductInput?.removeAttribute("aria-activedescendant");
  activeProductInput = null;
  activeProductRow = null;
}

function moveProductMenuSelection(direction) {
  const options = [...getProductMenu().querySelectorAll("[data-product-id]")];
  if (!options.length || !activeProductInput) return;
  activeProductIndex = (activeProductIndex + direction + options.length) % options.length;
  options.forEach((option, index) => {
    const selected = index === activeProductIndex;
    option.classList.toggle("active", selected);
    option.setAttribute("aria-selected", String(selected));
  });
  activeProductInput.setAttribute("aria-activedescendant", options[activeProductIndex].id);
}

function chooseActiveProduct() {
  const option = getProductMenu()?.querySelectorAll("[data-product-id]")[activeProductIndex];
  option?.click();
}

function buildOrderRow(item = {}) {
  const row = document.createElement("tr");
  row.className = "product-row";
  const selectedProduct = getProductById(item.product_id) || null;
  const selectedName = selectedProduct?.name || item.product_name || "";
  const configuredPrice = selectedProduct?.unit_price;
  const configuredGst = selectedProduct?.gst_percent;
  row.innerHTML = `
    <td>
      <div class="product-combobox">
        <input class="product-select" data-product-select autocomplete="off" placeholder="Select Product" role="combobox"
          aria-autocomplete="list" aria-expanded="false" aria-controls="product-dropdown-menu" value="${escapeHtml(selectedName)}">
        <button class="product-dropdown-toggle" type="button" data-toggle-products aria-label="Show product options">▾</button>
      </div>
    </td>
    <td><input class="unit-price" type="number" min="0" step="0.01" placeholder="Enter price" value="${escapeHtml(item.unit_price ?? configuredPrice ?? "")}" ${configuredPrice !== null && configuredPrice !== undefined ? "readonly" : ""}></td>
    <td><input class="item-quantity" type="number" min="1" step="1" value="${escapeHtml(item.quantity || 1)}"></td>
    <td><input class="gst-input" type="number" min="0" max="100" step="0.01" placeholder="Enter GST" value="${escapeHtml(item.gst_percent ?? configuredGst ?? "")}" ${configuredGst !== null && configuredGst !== undefined ? "readonly" : ""}></td>
    <td class="item-total">${formatCurrency(item.total_cost || 0)}</td>
    <td><button class="item-remove" type="button" data-remove-row>×</button></td>
  `;
  const select = row.querySelector("[data-product-select]");
  const toggle = row.querySelector("[data-toggle-products]");
  const quantityInput = row.querySelector(".item-quantity");
  const gstInput = row.querySelector(".gst-input");
  const unitPriceInput = row.querySelector(".unit-price");

  const refresh = () => {
    const quantity = Number(quantityInput.value || 0);
    const gstPercent = Number(gstInput.value || 0);
    const unitPrice = Number(unitPriceInput.value || 0);
    const subtotal = unitPrice * quantity;
    const gstAmount = subtotal * (gstPercent / 100);
    const total = subtotal + gstAmount;
    row.querySelector(".item-total").textContent = formatCurrency(total);
    computeOrderTotals();
  };

  const applyProductDetails = () => {
    const product = getProductByName(select.value);
    if (!product) {
      unitPriceInput.value = "";
      unitPriceInput.readOnly = false;
      gstInput.value = "";
      gstInput.readOnly = false;
    } else {
      unitPriceInput.value = product.unit_price ?? "";
      unitPriceInput.readOnly = product.unit_price !== null && product.unit_price !== undefined;
      gstInput.value = product.gst_percent ?? "";
      gstInput.readOnly = product.gst_percent !== null && product.gst_percent !== undefined;
    }
    refresh();
  };

  select.addEventListener("focus", () => openProductMenu(select, row));
  select.addEventListener("click", () => openProductMenu(select, row));
  select.addEventListener("input", () => {
    openProductMenu(select, row, select.value);
    refresh();
  });
  select.addEventListener("change", applyProductDetails);
  select.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (productMenu?.hidden) {
        openProductMenu(select, row);
        if (event.key === "ArrowUp") moveProductMenuSelection(-1);
      } else {
        moveProductMenuSelection(event.key === "ArrowDown" ? 1 : -1);
      }
    } else if (event.key === "Enter" && productMenu && !productMenu.hidden) {
      event.preventDefault();
      chooseActiveProduct();
    } else if (event.key === "Escape") {
      closeProductMenu();
    }
  });
  select.addEventListener("blur", () => setTimeout(() => {
    if (document.activeElement !== select && !productMenu?.contains(document.activeElement)) {
      closeProductMenu();
    }
  }, 0));
  toggle.addEventListener("click", () => {
    if (productMenu && !productMenu.hidden && activeProductInput === select) {
      closeProductMenu();
      return;
    }
    select.focus();
    openProductMenu(select, row, "");
  });
  unitPriceInput.addEventListener("input", refresh);
  quantityInput.addEventListener("input", refresh);
  gstInput.addEventListener("input", refresh);
  row.querySelector("[data-remove-row]").addEventListener("click", () => {
    if (activeProductRow === row) closeProductMenu();
    row.remove();
    computeOrderTotals();
  });
  refresh();
  return row;
}

function addProductRow(item = {}) {
  document.querySelector("#order-items-body").append(buildOrderRow(item));
  computeOrderTotals();
}

function computeOrderTotals() {
  const rows = [...document.querySelectorAll(".product-row")];
  let subtotal = 0;
  let totalGst = 0;
  rows.forEach((row) => {
    const product = getProductByName(row.querySelector("[data-product-select]").value);
    const quantity = Number(row.querySelector(".item-quantity").value || 0);
    const gstPercent = Number(row.querySelector(".gst-input").value || 0);
    const unitPrice = Number(row.querySelector(".unit-price").value || 0);
    const lineSubtotal = unitPrice * quantity;
    const gstAmount = lineSubtotal * (gstPercent / 100);
    subtotal += lineSubtotal;
    totalGst += gstAmount;
  });
  const discount = Number(document.querySelector("#discount-input").value || 0);
  const grandTotal = subtotal + totalGst - discount;
  document.querySelector("#subtotal-value").textContent = formatCurrency(subtotal);
  document.querySelector("#gst-value").textContent = formatCurrency(totalGst);
  document.querySelector("#grand-total-value").textContent = formatCurrency(grandTotal);
}

function showOrderFormError(message) {
  orderFormError.textContent = message;
  orderFormError.hidden = false;
  orderFormError.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function getSelectedAddressValue(select) {
  if (!select || !select.value) return null;
  const [kind, addressId] = select.value.split(":");
  return { kind, addressId };
}

async function loadFarmsForOrder() {
  try {
    const { farms } = await api("/api/farms?all=1");
    const farmSelect = document.querySelector("#farm-select");
    const previousValue = farmSelect.value;
    farmSelect.innerHTML = '<option value="">Select Farm</option>' + farms.map((farm) => `<option value="${farm.id}">${farm.farm_name}</option>`).join("") + '<option value="__new__">＋ Add New Client</option>';
    if (previousValue) farmSelect.value = previousValue;
    if (farmSelect.value === "" || farmSelect.value === "__new__") {
      farmSelect.value = "";
    }
    if (farmSelect.value) {
      await selectFarmForOrder(farmSelect.value);
    } else {
      clearAddressDropdowns();
    }
  } catch (error) {
    showToast(error.message);
  }
}

function clearAddressDropdowns() {
  const billing = document.querySelector("#billing-address-select");
  const delivery = document.querySelector("#delivery-address-select");
  billing.innerHTML = '<option value="">Select billing address</option>';
  delivery.innerHTML = '<option value="">Select delivery address</option>';
  billing.disabled = true;
  delivery.disabled = true;
  document.querySelector("#same-as-billing").checked = false;
  document.querySelector("#same-as-billing").disabled = true;
  selectedOrderFarm = null;
  renderOrderAddressPreviews(null);
}

async function selectFarmForOrder(farmId) {
  const billingSelect = document.querySelector("#billing-address-select");
  const deliverySelect = document.querySelector("#delivery-address-select");
  const requestId = ++orderFarmRequestId;
  clearAddressDropdowns();
  if (!farmId || farmId === "__new__") {
    if (farmId === "__new__") {
      setPage("crm");
      openForm();
    }
    clearAddressDropdowns();
    return;
  }
  try {
    const { farm } = await api(`/api/farms/${encodeURIComponent(farmId)}`);
    if (requestId !== orderFarmRequestId || document.querySelector("#farm-select").value !== farmId) return;
    selectedOrderFarm = farm;
    const billingAddresses = farm.billing_addresses || [];
    const deliveryAddresses = farm.delivery_addresses || [];
    const billingOptions = billingAddresses.map((address, index) =>
      `<option value="billing:${index}">${escapeHtml(address.label || `Billing Address ${index + 1}`)}</option>`).join("");
    const deliveryOptions = deliveryAddresses.map((address, index) =>
      `<option value="delivery:${index}">${escapeHtml(address.label || `Delivery Address ${index + 1}`)}</option>`).join("");
    billingSelect.innerHTML = `<option value="">Select billing address</option><option value="billing:farm">Same as Farm Address</option>${billingOptions}`;
    deliverySelect.innerHTML = `<option value="">Select delivery address</option><option value="delivery:same-billing">Same as Billing Address</option>${deliveryOptions}`;
    billingSelect.disabled = false;
    deliverySelect.disabled = false;
    document.querySelector("#same-as-billing").disabled = false;
    billingSelect.value = "";
    deliverySelect.value = "";
    renderOrderAddressPreviews(farm);
  } catch (error) {
    showToast(error.message);
  }
}

function renderOrderAddressPreviews(farm) {
  const billingValue = document.querySelector("#billing-address-select").value;
  const deliveryValue = document.querySelector("#delivery-address-select").value;
  const billingAddress = farm
    ? resolveOrderAddress(farm, "billing", billingValue)
    : null;
  const deliveryAddress = farm
    ? resolveOrderAddress(farm, "delivery", deliveryValue)
    : null;
  document.querySelector("#billing-address-preview").textContent =
    billingAddress ? formatAddress(billingAddress) || "Address details not provided" : "Select a billing address.";
  document.querySelector("#delivery-address-preview").textContent =
    deliveryAddress ? formatAddress(deliveryAddress) || "Address details not provided" : "Select a delivery address.";
}

document.querySelector("#farm-select").addEventListener("change", async (event) => {
  const value = event.target.value;
  if (value === "__new__") {
    clearAddressDropdowns();
    setPage("crm");
    openForm();
    return;
  }
  await selectFarmForOrder(value);
});

document.querySelector("#order-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  orderFormError.hidden = true;
  const form = event.currentTarget;
  const farmId = document.querySelector("#farm-select").value;
  const billingValue = document.querySelector("#billing-address-select").value;
  const deliveryValue = document.querySelector("#delivery-address-select").value;
  if (!farmId) {
    showOrderFormError("Select a farm before submitting the order.");
    return;
  }
  const rows = [...document.querySelectorAll(".product-row")];
  if (!rows.length) {
    showOrderFormError("Add at least one product row to the order.");
    return;
  }
  const items = rows.map((row) => {
    const product = getProductByName(row.querySelector("[data-product-select]").value);
    const quantity = Number(row.querySelector(".item-quantity").value || 0);
    const gstPercent = Number(row.querySelector(".gst-input").value || 0);
    const unitPriceInput = row.querySelector(".unit-price").value;
    const gstInput = row.querySelector(".gst-input").value;
    if (!product || quantity <= 0) return null;
    if (unitPriceInput === "" || gstInput === "") return null;
    return {
      product_id: product.id,
      unit_price: Number(unitPriceInput),
      quantity,
      gst_percent: gstPercent,
    };
  }).filter(Boolean);
  if (!items.length) {
    showOrderFormError("Select a product, enter its unit price and GST, and set a quantity greater than zero.");
    return;
  }
  if (rows.some((row) => {
    const name = row.querySelector("[data-product-select]").value;
    return getProductByName(name) && (!row.querySelector(".unit-price").value || !row.querySelector(".gst-input").value);
  })) {
    showOrderFormError("Enter a unit price and GST percentage for each selected product.");
    return;
  }
  if (!billingValue) {
    showOrderFormError("Select or create a billing address for the order.");
    return;
  }
  if (!deliveryValue) {
    showOrderFormError("Select or create a delivery address for the order.");
    return;
  }

  try {
    const { farm } = await api(`/api/farms/${encodeURIComponent(farmId)}`);
    const attachments = getAttachmentPayload();
    const payload = {
      farm_id: farmId,
      order_date: form.querySelector("#order-date").value || new Date().toISOString().slice(0, 10),
      preferred_transport: form.querySelector("#preferred-transport").value,
      expected_delivery_date: form.querySelector("#expected-delivery-date").value,
      notes: form.querySelector("#order-notes").value,
      discount_amount: Number(form.querySelector("#discount-input").value || 0),
      billing_address: resolveOrderAddress(farm, "billing", billingValue),
      delivery_address: resolveOrderAddress(farm, "delivery", deliveryValue),
      items,
      submitted: true,
      ...attachments,
    };
    const url = editingOrderId ? `/api/orders/${encodeURIComponent(editingOrderId)}` : "/api/orders";
    const method = editingOrderId ? "PUT" : "POST";
    const response = await api(url, { method, body: JSON.stringify(payload) });
    showToast("Order submitted successfully.");
    form.reset();
    document.querySelector("#order-number").value = response.order.order_number || "ORD-AUTO";
    document.querySelector("#order-items-body").replaceChildren();
    addProductRow();
    document.querySelector("#discount-input").value = 0;
    document.querySelector("#attachment-list").replaceChildren();
    editingOrderId = null;
    editingOrderRecord = null;
    computeOrderTotals();
    setPage("master-orders");
    await loadMasterOrders();
  } catch (error) {
    showOrderFormError(error.message);
  }
});

document.querySelector("#save-draft-button").addEventListener("click", async () => {
  orderFormError.hidden = true;
  const form = document.querySelector("#order-form");
  const farmId = document.querySelector("#farm-select").value;
  const rows = [...document.querySelectorAll(".product-row")];
  if (!farmId || !rows.length) {
    showOrderFormError("Select a farm and add at least one product line to save a draft.");
    return;
  }
  try {
    const { farm } = await api(`/api/farms/${encodeURIComponent(farmId)}`);
    const attachments = getAttachmentPayload();
    const payload = {
      farm_id: farmId,
      order_date: form.querySelector("#order-date").value || new Date().toISOString().slice(0, 10),
      preferred_transport: form.querySelector("#preferred-transport").value,
      expected_delivery_date: form.querySelector("#expected-delivery-date").value,
      notes: form.querySelector("#order-notes").value,
      discount_amount: Number(form.querySelector("#discount-input").value || 0),
      billing_address: resolveOrderAddress(farm, "billing", document.querySelector("#billing-address-select").value),
      delivery_address: resolveOrderAddress(farm, "delivery", document.querySelector("#delivery-address-select").value),
      items: rows.map((row) => ({
        product_id: getProductByName(row.querySelector("[data-product-select]").value)?.id || "",
        unit_price: row.querySelector(".unit-price").value,
        quantity: Number(row.querySelector(".item-quantity").value || 0),
        gst_percent: row.querySelector(".gst-input").value,
      })).filter((item) => item.product_id && item.quantity > 0),
      submitted: false,
      ...attachments,
    };
    const url = editingOrderId ? `/api/orders/${encodeURIComponent(editingOrderId)}` : "/api/orders";
    const method = editingOrderId ? "PUT" : "POST";
    const response = await api(url, { method, body: JSON.stringify(payload) });
    showToast("Draft saved successfully.");
    document.querySelector("#order-number").value = response.order.order_number || "ORD-AUTO";
    editingOrderId = response.order.id;
    editingOrderRecord = response.order;
  } catch (error) {
    showOrderFormError(error.message);
  }
});

async function loadMasterOrders() {
  try {
    const { orders } = await api("/api/orders");
    const body = document.querySelector("#master-orders-body");
    body.replaceChildren();
    if (!orders.length) {
      body.innerHTML = '<tr><td colspan="8">No submitted orders yet.</td></tr>';
      return;
    }
    orders.forEach((order) => {
      const row = document.createElement("tr");
      row.dataset.openOrder = order.id;
      row.tabIndex = 0;
      row.setAttribute("aria-label", `Open order ${order.order_number || order.id}`);
      row.innerHTML = `
        <td>${escapeHtml(order.order_number || order.id)}</td>
        <td>${escapeHtml(order.order_date)}</td>
        <td>${escapeHtml(order.farm_name || "—")}</td>
        <td>${escapeHtml(order.creator_name || "Not Recorded")}${order.creator_employee_id ? `<small>${escapeHtml(order.creator_employee_id)}</small>` : ""}</td>
        <td>${escapeHtml(order.products || "—")}</td>
        <td>${escapeHtml(order.quantity || 0)}</td>
        <td>${escapeHtml(order.grand_total || order.total_price || "₹ 0.00")}</td>
        <td>${escapeHtml(order.workflow_status || order.status || "submitted")}</td>
      `;
      body.append(row);
    });
  } catch (error) {
    showToast(error.message);
  }
}

document.querySelector("#master-orders-body").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-open-order]");
  if (row) openOrderDetails(row.dataset.openOrder);
});
document.querySelector("#master-orders-body").addEventListener("keydown", (event) => {
  const row = event.target.closest("tr[data-open-order]");
  if (row && event.target === row && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    openOrderDetails(row.dataset.openOrder);
  }
});

document.querySelector("#add-client-button").addEventListener("click", () => {
  setPage("crm");
  openForm();
});

document.querySelector("#add-product-row").addEventListener("click", () => addProductRow());
document.querySelector("#dcr-form").addEventListener("submit", saveDcrReport);
document.querySelector("#cancel-dcr-edit").addEventListener("click", resetDcrForm);
document.querySelector("#add-dcr-visit").addEventListener("click", () => {
  document.querySelector("#dcr-visits").append(createDcrVisit());
});
document.querySelector("#dcr-allowance").addEventListener("input", computeDcrTotals);
document.querySelector("#dcr-hotel").addEventListener("input", computeDcrTotals);
document.querySelector("#dcr-receipt-input").addEventListener("change", async (event) => {
  const files = Array.from(event.target.files || []);
  event.target.value = "";
  if (!files.length) return;
  if (dcrKeptReceiptIds.length + dcrNewReceipts.length + files.length > 10) {
    dcrFormMessage("Attach no more than 10 receipts.");
    return;
  }
  try {
    const receipts = await Promise.all(files.map(readDcrReceipt));
    dcrNewReceipts.push(...receipts);
    dcrFormMessage("");
    renderDcrReceipts();
  } catch (error) {
    dcrFormMessage(error.message);
  }
});
document.querySelectorAll(".dcr-tab").forEach((tab) => tab.addEventListener("click", () => {
  setDcrTab(tab.dataset.dcrTab);
  if (tab.dataset.dcrTab === "monthly") loadDcrMonthlySummary();
}));
document.querySelector("#dcr-month").addEventListener("change", loadDcrMonthlySummary);
document.querySelector("#dcr-year").addEventListener("change", loadDcrMonthlySummary);
document.querySelector("#dcr-monthly-rows").addEventListener("click", (event) => {
  const button = event.target.closest("[data-view-dcr]");
  const row = event.target.closest("tr[data-open-dcr]");
  const reportId = button?.dataset.viewDcr || row?.dataset.openDcr;
  if (reportId) openDcrReport(reportId);
});
document.querySelector("#dcr-monthly-rows").addEventListener("keydown", (event) => {
  const row = event.target.closest("tr[data-open-dcr]");
  if (row && event.target === row && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    openDcrReport(row.dataset.openDcr);
  }
});
document.querySelector("#edit-dcr-report").addEventListener("click", (event) => {
  editDcrReport(event.currentTarget.dataset.reportId);
});
document.querySelector("#print-dcr-summary").addEventListener("click", printDcrSummary);
document.querySelector("#discount-input").addEventListener("input", computeOrderTotals);
document.querySelector("#po-file-input").addEventListener("change", (event) => {
  const files = Array.from(event.target.files || []);
  if (!files.length) return;
  const list = document.querySelector("#attachment-list");
  const readers = files.map((file) => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const raw = String(reader.result || "");
      resolve({
        filename: file.name,
        contentType: file.type || "application/octet-stream",
        content: raw.includes(",") ? raw.split(",")[1] : raw,
      });
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  }));
  Promise.all(readers).then((entries) => {
    entries.forEach((entry) => {
      const item = document.createElement("li");
      item.dataset.filename = entry.filename;
      item.dataset.content = entry.content;
      item.dataset.contentType = entry.contentType;
      item.textContent = entry.filename;
      const removeButton = document.createElement("button");
      removeButton.type = "button";
      removeButton.textContent = "Remove";
      removeButton.addEventListener("click", () => item.remove());
      item.appendChild(removeButton);
      list.appendChild(item);
    });
    event.target.value = "";
  });
});
document.querySelector("#same-as-billing").addEventListener("change", (event) => {
  const deliverySelect = document.querySelector("#delivery-address-select");
  if (event.target.checked) {
    deliverySelect.value = "delivery:same-billing";
  } else if (deliverySelect.value === "delivery:same-billing") {
    deliverySelect.value = "";
  }
  renderOrderAddressPreviews(selectedOrderFarm);
});

document.querySelector("#billing-address-select").addEventListener("change", () => {
  if (document.querySelector("#same-as-billing").checked) {
    document.querySelector("#delivery-address-select").value = "delivery:same-billing";
  }
  renderOrderAddressPreviews(selectedOrderFarm);
});
document.querySelector("#delivery-address-select").addEventListener("change", (event) => {
  document.querySelector("#same-as-billing").checked =
    event.target.value === "delivery:same-billing";
  renderOrderAddressPreviews(selectedOrderFarm);
});

function todayIsoDate() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function dcrFormMessage(message) {
  dcrFormError.textContent = message;
  dcrFormError.hidden = !message;
}

async function loadDcrSetup() {
  try {
    const [{ regions }, { farms }] = await Promise.all([
      api("/api/dcr/config"),
      api("/api/farms?all=1"),
    ]);
    dcrRegions = regions || [];
    dcrFarms = farms || [];
    const location = document.querySelector("#dcr-location");
    location.replaceChildren(new Option(dcrRegions.length ? "Select location" : "No locations configured", ""));
    dcrRegions.forEach((region) => location.add(new Option(region, region)));
    location.disabled = dcrRegions.length === 0;
    document.querySelector("#dcr-region-hint").hidden = dcrRegions.length > 0;
    document.querySelector("#dcr-visits").replaceChildren(createDcrVisit(), createDcrVisit());
    renderDcrReceipts();
  } catch (error) {
    showToast(`DCR setup could not be loaded: ${error.message}`);
  }
}

function createDcrVisit(data = {}) {
  const card = document.createElement("article");
  card.className = "dcr-visit-card";
  card.innerHTML = `
    <div class="dcr-visit-title">
      <h3>CLIENT VISIT</h3>
      <button class="remove-button" type="button" data-remove-visit aria-label="Remove client visit">×</button>
    </div>
    <div class="dcr-visit-fields">
      <div class="field dcr-farm-picker">
        <span>FARM NAME <b>*</b></span>
        <input class="dcr-farm-search" type="search" placeholder="Search CRM farms" aria-label="Search CRM farms">
        <select data-visit-field="farm_id" aria-label="Select CRM farm"><option value="">Select farm</option></select>
      </div>
      <label class="field">DISTANCE (KM)<input data-visit-field="distance_km" type="number" min="0" step="0.1" placeholder="0"></label>
      <label class="field">TRAVEL EXPENSE (₹)<input data-visit-field="travel_expense" type="number" min="0" step="0.01" placeholder="0"></label>
      <label class="field dcr-wide">PRODUCTS DISCUSSED<input data-visit-field="products_discussed" type="text" placeholder="Enter products discussed"></label>
      <label class="field dcr-wide">NOTES<textarea data-visit-field="notes" rows="3" placeholder="Visit notes"></textarea></label>
    </div>`;
  const farmSearch = card.querySelector(".dcr-farm-search");
  const farmSelect = card.querySelector('[data-visit-field="farm_id"]');
  fillDcrFarmSelect(farmSelect, "", data.farm_id || "");
  const selectedFarm = dcrFarms.find((farm) => farm.id === data.farm_id);
  if (selectedFarm) farmSearch.value = selectedFarm.farm_name;
  farmSearch.addEventListener("input", () => {
    const selected = dcrFarms.find((farm) => farm.id === farmSelect.value);
    const keepId = selected && selected.farm_name.toLocaleLowerCase().includes(farmSearch.value.trim().toLocaleLowerCase())
      ? selected.id
      : "";
    fillDcrFarmSelect(farmSelect, farmSearch.value, keepId);
  });
  farmSelect.addEventListener("change", () => {
    const farm = dcrFarms.find((item) => item.id === farmSelect.value);
    if (farm) farmSearch.value = farm.farm_name;
  });
  ["distance_km", "travel_expense", "products_discussed", "notes"].forEach((name) => {
    const input = card.querySelector(`[data-visit-field="${name}"]`);
    input.value = data[name] || "";
    if (name === "travel_expense") input.addEventListener("input", computeDcrTotals);
  });
  card.querySelector("[data-remove-visit]").addEventListener("click", () => {
    card.remove();
    computeDcrTotals();
  });
  return card;
}

function fillDcrFarmSelect(select, query = "", selectedId = "") {
  const normalizedQuery = query.trim().toLocaleLowerCase();
  const filtered = dcrFarms.filter((farm) => farm.farm_name.toLocaleLowerCase().includes(normalizedQuery));
  select.replaceChildren(new Option("Select farm", ""));
  if (selectedId && !filtered.some((farm) => farm.id === selectedId)) {
    const selectedFarm = dcrFarms.find((farm) => farm.id === selectedId);
    if (selectedFarm) select.add(new Option(selectedFarm.farm_name, selectedFarm.id));
  }
  filtered.forEach((farm) => select.add(new Option(farm.farm_name, farm.id)));
  if (!filtered.length && !selectedId) {
    select.add(new Option(dcrFarms.length ? "No matching CRM farms" : "No CRM farms registered", ""));
  }
  select.value = selectedId;
}

function computeDcrTotals() {
  const allowance = Number(document.querySelector("#dcr-allowance").value || 0);
  const hotel = Number(document.querySelector("#dcr-hotel").value || 0);
  const travel = Array.from(document.querySelectorAll('[data-visit-field="travel_expense"]'))
    .reduce((sum, input) => sum + Number(input.value || 0), 0);
  document.querySelector("#dcr-total-travel").value = formatCurrency(travel);
  document.querySelector("#dcr-total-expense").value = formatCurrency(allowance + hotel + travel);
}

function renderDcrReceipts() {
  const list = document.querySelector("#dcr-receipt-list");
  list.replaceChildren();
  (dcrEditingRecord?.receipts || []).filter((receipt) => dcrKeptReceiptIds.includes(receipt.id)).forEach((receipt) => {
    const item = document.createElement("li");
    const url = `/api/dcr/${encodeURIComponent(dcrReportId)}/receipts/${encodeURIComponent(receipt.id)}`;
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = receipt.filename;
    item.append(link);
    const downloadLink = document.createElement("a");
    downloadLink.href = `${url}?download=1`;
    downloadLink.textContent = "Download";
    item.append(downloadLink);
    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.textContent = "Remove";
    removeButton.addEventListener("click", () => {
      dcrKeptReceiptIds = dcrKeptReceiptIds.filter((id) => id !== receipt.id);
      renderDcrReceipts();
    });
    item.append(removeButton);
    list.append(item);
  });
  dcrNewReceipts.forEach((receipt, index) => {
    const item = document.createElement("li");
    item.append(document.createTextNode(receipt.filename));
    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.textContent = "Remove";
    removeButton.addEventListener("click", () => {
      dcrNewReceipts.splice(index, 1);
      renderDcrReceipts();
    });
    item.append(removeButton);
    list.append(item);
  });
}

function readDcrReceipt(file) {
  const extension = file.name.split(".").pop().toLocaleLowerCase();
  const allowedTypes = new Set(["image/jpeg", "image/png", "application/pdf"]);
  const allowedExtensions = new Set(["jpg", "jpeg", "png", "pdf"]);
  if (!allowedExtensions.has(extension) || (file.type && !allowedTypes.has(file.type))) {
    return Promise.reject(new Error(`${file.name}: attach only JPG, PNG, or PDF files.`));
  }
  if (!file.size || file.size > 5_000_000) {
    return Promise.reject(new Error(`${file.name}: each receipt must be no larger than 5 MB.`));
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const raw = String(reader.result || "");
      resolve({
        filename: file.name,
        content_type: file.type || (extension === "pdf" ? "application/pdf" : extension === "png" ? "image/png" : "image/jpeg"),
        content_base64: raw.includes(",") ? raw.split(",")[1] : raw,
      });
    };
    reader.onerror = () => reject(new Error(`${file.name}: the file could not be read.`));
    reader.readAsDataURL(file);
  });
}

function getDcrPayload() {
  const visits = Array.from(document.querySelectorAll(".dcr-visit-card")).map((card) => {
    const value = (name) => card.querySelector(`[data-visit-field="${name}"]`).value.trim();
    return {
      farm_id: value("farm_id"),
      distance_km: value("distance_km"),
      travel_expense: value("travel_expense"),
      products_discussed: value("products_discussed"),
      notes: value("notes"),
    };
  });
  return {
    report_date: document.querySelector("#dcr-date").value,
    location: document.querySelector("#dcr-location").value,
    daily_allowance: document.querySelector("#dcr-allowance").value || "0",
    hotel_expense: document.querySelector("#dcr-hotel").value || "0",
    visits,
    keep_receipt_ids: dcrKeptReceiptIds,
    receipts: dcrNewReceipts,
  };
}

function resetDcrForm() {
  document.querySelector("#dcr-form").reset();
  document.querySelector("#dcr-date").value = todayIsoDate();
  document.querySelector("#dcr-location").value = "";
  document.querySelector("#dcr-allowance").value = "0";
  document.querySelector("#dcr-hotel").value = "0";
  document.querySelector("#dcr-visits").replaceChildren(createDcrVisit(), createDcrVisit());
  dcrReportId = null;
  dcrEditingRecord = null;
  dcrKeptReceiptIds = [];
  dcrNewReceipts = [];
  document.querySelector("#save-dcr-report").textContent = "SAVE DCR REPORT";
  document.querySelector("#cancel-dcr-edit").hidden = true;
  document.querySelector("#dcr-receipt-input").value = "";
  dcrFormMessage("");
  renderDcrReceipts();
  computeDcrTotals();
}

function setDcrTab(tabName) {
  document.querySelectorAll(".dcr-tab").forEach((tab) => {
    const selected = tab.dataset.dcrTab === tabName;
    tab.classList.toggle("active", selected);
    tab.setAttribute("aria-selected", String(selected));
  });
  document.querySelector("#dcr-daily-panel").hidden = tabName !== "daily";
  document.querySelector("#dcr-monthly-panel").hidden = tabName !== "monthly";
}

async function saveDcrReport(event) {
  event.preventDefault();
  dcrFormMessage("");
  const form = document.querySelector("#dcr-form");
  if (!form.reportValidity()) return;
  const saveButton = document.querySelector("#save-dcr-report");
  saveButton.disabled = true;
  saveButton.textContent = "SAVING…";
  try {
    const method = dcrReportId ? "PUT" : "POST";
    const url = dcrReportId ? `/api/dcr/${encodeURIComponent(dcrReportId)}` : "/api/dcr";
    const { report } = await api(url, { method, body: JSON.stringify(getDcrPayload()) });
    showToast("DCR report saved successfully.");
    resetDcrForm();
    await loadDcrYears();
    document.querySelector("#dcr-month").value = String(Number(report.report_date.slice(5, 7)));
    document.querySelector("#dcr-year").value = report.report_date.slice(0, 4);
    setDcrTab("monthly");
    await loadDcrMonthlySummary();
    await openDcrReport(report.id);
  } catch (error) {
    if (error.status === 409 && error.payload?.duplicate_id) {
      dcrFormError.replaceChildren(document.createTextNode(`${error.message} `));
      const link = document.createElement("button");
      link.type = "button";
      link.className = "text-button";
      link.textContent = "Open existing report";
      link.addEventListener("click", () => openDcrReport(error.payload.duplicate_id));
      dcrFormError.append(link);
      dcrFormError.hidden = false;
    } else {
      dcrFormMessage(error.message);
    }
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = dcrReportId ? "UPDATE DCR REPORT" : "SAVE DCR REPORT";
  }
}

async function loadDcrYears() {
  try {
    const { years } = await api("/api/dcr/years");
    const select = document.querySelector("#dcr-year");
    const selected = select.value;
    select.replaceChildren(...years.map((year) => new Option(String(year), String(year))));
    select.value = years.includes(Number(selected)) ? selected : String(new Date().getFullYear());
  } catch (error) {
    showToast(`DCR report years could not be loaded: ${error.message}`);
  }
}

function renderDcrMonthlySummary(reports) {
  const body = document.querySelector("#dcr-monthly-rows");
  body.replaceChildren();
  let allowance = 0;
  let travel = 0;
  let hotel = 0;
  let total = 0;
  reports.forEach((report) => {
    allowance += Number(report.daily_allowance || 0);
    travel += Number(report.total_travel || 0);
    hotel += Number(report.hotel_expense || 0);
    total += Number(report.total_expense || 0);
    const row = document.createElement("tr");
    row.dataset.openDcr = report.id;
    row.tabIndex = 0;
    row.setAttribute("aria-label", `Open DCR report for ${report.report_date}`);
    row.innerHTML = `
      <td>${escapeHtml(report.report_date)}</td>
      <td>${escapeHtml(report.location || "—")}</td>
      <td>${formatCurrency(report.daily_allowance)}</td>
      <td>${formatCurrency(report.total_travel)}</td>
      <td>${formatCurrency(report.hotel_expense)}</td>
      <td><strong>${formatCurrency(report.total_expense)}</strong></td>
      <td><button class="text-button" type="button" data-view-dcr="${escapeHtml(report.id)}">View report</button></td>`;
    body.append(row);
  });
  if (!reports.length) body.innerHTML = '<tr><td colspan="7">No DCR reports for this month.</td></tr>';
  document.querySelector("#dcr-monthly-totals").innerHTML = [
    ["Reports", reports.length],
    ["Daily Allowance", formatCurrency(allowance)],
    ["Travel Expenses", formatCurrency(travel)],
    ["Hotel Expenses", formatCurrency(hotel)],
    ["Total Expenses", formatCurrency(total)],
  ].map(([label, value]) => `<div class="dcr-monthly-total"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");
}

async function loadDcrMonthlySummary() {
  const month = document.querySelector("#dcr-month").value;
  const year = document.querySelector("#dcr-year").value || String(new Date().getFullYear());
  if (!month) return;
  try {
    const { reports } = await api(`/api/dcr?year=${encodeURIComponent(year)}&month=${encodeURIComponent(month)}`);
    dcrMonthlyReports = reports || [];
    renderDcrMonthlySummary(dcrMonthlyReports);
  } catch (error) {
    showToast(`Monthly DCR reports could not be loaded: ${error.message}`);
  }
}

function renderDcrReportDetails(report) {
  const content = document.querySelector("#dcr-view-content");
  const visits = report.visits || [];
  const receipts = report.receipts || [];
  const visitMarkup = visits.length ? visits.map((visit, index) => `
    <article class="dcr-view-visit">
      <h4>CLIENT VISIT ${index + 1}: ${escapeHtml(visit.farm_name || "—")}</h4>
      <p><strong>Visited by:</strong> ${escapeHtml(visit.visitor_name || "Not Recorded")}</p>
      <p><strong>Distance:</strong> ${escapeHtml(visit.distance_km)} km &nbsp; <strong>Travel:</strong> ${formatCurrency(visit.travel_expense)}</p>
      <p><strong>Products discussed:</strong> ${escapeHtml(visit.products_discussed || "—")}</p>
      <p><strong>Notes:</strong> ${escapeHtml(visit.notes || "—")}</p>
    </article>`).join("") : "<p>No client visits recorded.</p>";
  const receiptMarkup = receipts.length ? receipts.map((receipt) => {
    const url = `/api/dcr/${encodeURIComponent(report.id)}/receipts/${encodeURIComponent(receipt.id)}`;
    return `<span><a href="${url}" target="_blank" rel="noopener">${escapeHtml(receipt.filename)} (View)</a> · <a href="${url}?download=1">Download</a></span>`;
  }).join("") : "<p>No receipts attached.</p>";
  content.innerHTML = `
    <section class="dcr-view-section"><h3>REPORT INFORMATION</h3>
      <div class="dcr-view-grid">
        <div class="detail-field"><span>Date</span><strong>${escapeHtml(report.report_date)}</strong></div>
        <div class="detail-field"><span>Location</span><strong>${escapeHtml(report.location || "—")}</strong></div>
        <div class="detail-field"><span>Claimed By / Sales Representative</span><strong>${escapeHtml(report.sales_rep_name || "Not Recorded")}${report.sales_rep_employee_id ? ` · ${escapeHtml(report.sales_rep_employee_id)}` : ""}</strong></div>
        <div class="detail-field"><span>Daily Allowance</span><strong>${formatCurrency(report.daily_allowance)}</strong></div>
        <div class="detail-field"><span>Hotel Expense</span><strong>${formatCurrency(report.hotel_expense)}</strong></div>
        <div class="detail-field"><span>Total Travel</span><strong>${formatCurrency(report.total_travel)}</strong></div>
        <div class="detail-field"><span>Total Expense</span><strong>${formatCurrency(report.total_expense)}</strong></div>
        <div class="detail-field"><span>Expense Review</span><strong>${escapeHtml(report.expense_review_status || "Pending Review")}</strong></div>
        ${report.expense_review_remarks ? `<div class="detail-field"><span>Review Remarks</span><strong>${escapeHtml(report.expense_review_remarks)}</strong></div>` : ""}
      </div>
    </section>
    <section class="dcr-view-section"><h3>CLIENT VISITS</h3>${visitMarkup}</section>
    <section class="dcr-view-section"><h3>RECEIPTS</h3><div class="dcr-receipt-links">${receiptMarkup}</div></section>`;
  document.querySelector("#dcr-view-title").textContent = `Daily Report · ${report.report_date}`;
  document.querySelector("#edit-dcr-report").dataset.reportId = report.id;
}

async function openDcrReport(reportId) {
  try {
    const { report } = await api(`/api/dcr/${encodeURIComponent(reportId)}`);
    renderDcrReportDetails(report);
    document.querySelector("#edit-dcr-report").hidden = currentUser?.role !== "SALES_REP";
    dcrViewOverlay.hidden = false;
  } catch (error) {
    showToast(`DCR report could not be opened: ${error.message}`);
  }
}

async function editDcrReport(reportId) {
  try {
    const { report } = await api(`/api/dcr/${encodeURIComponent(reportId)}`);
    dcrReportId = report.id;
    dcrEditingRecord = report;
    dcrKeptReceiptIds = report.receipts.map((receipt) => receipt.id);
    dcrNewReceipts = [];
    document.querySelector("#dcr-date").value = report.report_date;
    document.querySelector("#dcr-location").value = report.location;
    document.querySelector("#dcr-allowance").value = report.daily_allowance;
    document.querySelector("#dcr-hotel").value = report.hotel_expense;
    document.querySelector("#dcr-visits").replaceChildren(
      ...(report.visits.length ? report.visits.map((visit) => createDcrVisit(visit)) : [createDcrVisit(), createDcrVisit()]),
    );
    document.querySelector("#save-dcr-report").textContent = "UPDATE DCR REPORT";
    document.querySelector("#cancel-dcr-edit").hidden = false;
    renderDcrReceipts();
    computeDcrTotals();
    dcrViewOverlay.hidden = true;
    setDcrTab("daily");
    setPage("dcr");
    document.querySelector("#dcr-date").focus();
  } catch (error) {
    showToast(`DCR report could not be edited: ${error.message}`);
  }
}

function printDcrSummary() {
  const monthName = document.querySelector("#dcr-month").selectedOptions[0]?.textContent || "";
  const year = document.querySelector("#dcr-year").value;
  const rows = dcrMonthlyReports.map((report) => `
    <tr><td>${escapeHtml(report.report_date)}</td><td>${escapeHtml(report.location || "—")}</td>
    <td>${formatCurrency(report.daily_allowance)}</td><td>${formatCurrency(report.total_travel)}</td>
    <td>${formatCurrency(report.hotel_expense)}</td><td>${formatCurrency(report.total_expense)}</td></tr>`).join("");
  const totals = Array.from(document.querySelectorAll("#dcr-monthly-totals .dcr-monthly-total"))
    .map((item) => `<span>${escapeHtml(item.querySelector("span").textContent)}: <strong>${escapeHtml(item.querySelector("strong").textContent)}</strong></span>`)
    .join("");
  document.querySelector("#dcr-print-document").innerHTML = `
    <h1>Allygrin Pharma · DCR &amp; Expenses</h1>
    <p>Monthly Summary · ${escapeHtml(monthName)} ${escapeHtml(year)}</p>
    <table><thead><tr><th>Date</th><th>Location</th><th>Allowance</th><th>Travel</th><th>Hotel</th><th>Total</th></tr></thead><tbody>${rows || '<tr><td colspan="6">No DCR reports for this month.</td></tr>'}</tbody></table>
    <div class="dcr-print-totals">${totals}</div>`;
  document.body.classList.add("printing-dcr");
  window.print();
}

function authError(message) {
  const element = document.querySelector("#auth-error");
  element.textContent = message;
  element.hidden = !message;
}

function configureRoleNavigation(user) {
  const nav = document.querySelector("#role-navigation");
  const items = user?.role === "ADMIN"
    ? [["admin","Admin Dashboard"],["representatives","Sales Representatives"],["crm","CRM Overview"],["dcr","DCR & Expenses"],["master-orders","Orders"],["claims","Expense Claims"],["accounts","Accounts"],["admin","Product Management"]]
    : user?.role === "ACCOUNTS"
      ? [["accounts","Accounts Dashboard"],["master-orders","Orders"],["claims","Expense Claims"]]
      : [["home","Home"],["crm","CRM"],["dcr","DCR & Expenses"],["orders","Place Order"],["master-orders","Master Orders"],["claims","Monthly Claims"]];
  nav.replaceChildren(...items.map(([page,label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `nav-button${page === "home" || page === "admin" || page === "accounts" ? " active" : ""}`;
    button.dataset.page = page;
    button.textContent = label;
    button.addEventListener("click", () => setPage(page));
    return button;
  }));
  document.querySelector("#representative-label").textContent =
    user ? `${user.full_name} · ${user.role.replace("_"," ")}` : "Representative not configured";
  document.querySelector("#logout-button").hidden = !user;
}

async function loadNotifications() {
  if (!currentUser || authLegacyMode) return;
  try {
    const data = await api("/api/notifications");
    document.querySelector("#notification-count").textContent = data.unread;
    document.querySelector("#notification-list").innerHTML = data.notifications.length
      ? data.notifications.map((item) => `
        <button class="notification-item ${item.is_read ? "" : "unread"}" type="button" data-notification="${escapeHtml(item.id)}" data-link="${escapeHtml(item.link_type)}" data-link-id="${escapeHtml(item.link_id)}">
          <strong>${escapeHtml(item.title)}</strong><span>${escapeHtml(item.message)}</span><small>${escapeHtml(item.created_at)}</small>
        </button>`).join("")
      : "<p>No notifications.</p>";
  } catch (error) {
    showToast(error.message);
  }
}

async function loadAdminUsers() {
  try {
    const { users } = await api("/api/admin/users");
    document.querySelector("#admin-users-body").innerHTML = users.map((user) => `
      <tr><td>${escapeHtml(user.full_name)}<small>${escapeHtml(user.employee_id || "—")}</small></td>
      <td>${escapeHtml(user.email)}</td><td>${escapeHtml(user.mobile)}</td>
      <td><select data-user-role="${escapeHtml(user.id)}"><option ${user.role==="SALES_REP"?"selected":""} value="SALES_REP">Sales Representative</option><option ${user.role==="ACCOUNTS"?"selected":""} value="ACCOUNTS">Accounts</option><option ${user.role==="ADMIN"?"selected":""} value="ADMIN">Admin</option></select></td>
      <td>${escapeHtml(user.status)}</td>
      <td><button class="button button-quiet" type="button" data-user-status="${escapeHtml(user.id)}" data-status="${user.status==="ACTIVE"?"DEACTIVATED":user.status==="PENDING APPROVAL"?"ACTIVE": "ACTIVE"}">${user.status==="ACTIVE"?"Deactivate":"Approve / Reactivate"}</button></td></tr>`).join("");
    await loadAdminProducts();
  } catch (error) {
    showToast(error.message);
  }
}

let adminRepresentatives = [];

async function loadAdminRepresentatives() {
  try {
    const { representatives } = await api("/api/admin/representatives");
    adminRepresentatives = representatives;
    renderAdminRepresentatives();
  } catch (error) {
    showToast(error.message);
  }
}

function renderAdminRepresentatives() {
  const search = document.querySelector("#rep-search").value.trim().toLocaleLowerCase();
  const status = document.querySelector("#rep-status-filter").value;
  const joinedFrom = document.querySelector("#rep-joined-from").value;
  const joinedTo = document.querySelector("#rep-joined-to").value;
  const body = document.querySelector("#admin-representatives-body");
  const matches = adminRepresentatives.filter((representative) => {
    const searchable = [
      representative.full_name,
      representative.employee_id,
      representative.email,
      representative.mobile,
    ].join(" ").toLocaleLowerCase();
    return (!search || searchable.includes(search))
      && (!status || representative.account_status === status)
      && (!joinedFrom || representative.created_at.slice(0, 10) >= joinedFrom)
      && (!joinedTo || representative.created_at.slice(0, 10) <= joinedTo);
  });
  body.innerHTML = matches.length ? matches.map((representative) => `
    <tr>
      <td><button class="farm-link" type="button" data-open-representative="${escapeHtml(representative.id)}">${escapeHtml(representative.full_name)}</button><small>${escapeHtml(representative.employee_id || "No employee ID")}</small></td>
      <td>${escapeHtml(representative.email)}</td><td>${escapeHtml(representative.mobile)}</td>
      <td><span class="rep-status-badge">${escapeHtml(representative.account_status)}</span></td>
      <td>${escapeHtml((representative.created_at || "").slice(0, 10) || "—")}</td>
      <td>${escapeHtml(representative.farms_created)}</td><td>${escapeHtml(representative.total_visits)}</td>
      <td>${escapeHtml(representative.total_orders)}</td><td>${formatCurrency(representative.total_sales)}</td>
      <td>${escapeHtml(representative.monthly_dcr_status)}</td>
      <td><button class="button button-quiet" type="button" data-open-representative="${escapeHtml(representative.id)}">View Details</button></td>
    </tr>`).join("") : '<tr><td colspan="11">No representatives match these filters.</td></tr>';
  document.querySelector("#rep-directory-empty").hidden = matches.length > 0;
}

function representativeProfileUrl() {
  const params = new URLSearchParams();
  const filterPairs = [
    ["orders_month", "#rep-orders-month"],
    ["orders_year", "#rep-orders-year"],
    ["orders_from", "#rep-orders-from"],
    ["orders_to", "#rep-orders-to"],
    ["farm_id", "#rep-orders-farm"],
    ["order_status", "#rep-orders-status"],
    ["dcr_month", "#rep-dcr-month"],
    ["dcr_year", "#rep-dcr-year"],
    ["dcr_from", "#rep-dcr-from"],
    ["dcr_to", "#rep-dcr-to"],
    ["claim_month", "#rep-claims-month"],
    ["claim_year", "#rep-claims-year"],
  ];
  for (const [parameter, selector] of filterPairs) {
    const value = document.querySelector(selector).value;
    if (value) params.set(parameter, value);
  }
  const query = params.toString();
  return `/api/admin/representatives/${encodeURIComponent(currentRepresentativeId)}/performance${query ? `?${query}` : ""}`;
}

async function openRepresentativeProfile(representativeId) {
  currentRepresentativeId = representativeId;
  representativeTab = "overview";
  document.querySelectorAll("[data-rep-tab]").forEach((button) => {
    button.classList.toggle("active", button.dataset.repTab === representativeTab);
    button.setAttribute("aria-selected", String(button.dataset.repTab === representativeTab));
  });
  document.querySelectorAll("[data-rep-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.repPanel !== representativeTab;
  });
  setPage("representative-profile");
}

function renderRepresentativeProfile(data) {
  const representative = data.representative;
  const summary = data.summary;
  document.querySelector("#rep-profile-title").textContent = representative.full_name;
  document.querySelector("#rep-profile-subtitle").textContent =
    `${representative.designation || "Sales Representative"} · ${representative.employee_id || "No employee ID"} · ${representative.account_status}`;
  document.querySelector("#rep-overview-cards").innerHTML = [
    ["Farms Created", summary.farms_created],
    ["Farm Visits", summary.total_visits],
    ["Orders Placed", summary.total_orders],
    ["Submitted Sales", formatCurrency(summary.total_sales)],
    ["DCR Days", summary.dcr_days],
    ["Assigned Farms", summary.assigned_farms],
  ].map(([label, value]) => `<article class="rep-summary-card"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></article>`).join("");
  document.querySelector("#rep-overview-details").innerHTML = [
    ["Email", representative.email],
    ["Mobile", representative.mobile],
    ["Employee ID", representative.employee_id || "—"],
    ["Designation", representative.designation || "—"],
    ["Account Status", representative.account_status],
    ["Date Joined", (representative.created_at || "").replace("T", " ").slice(0, 19)],
  ].map(([label, value]) => `<div><span class="profile-label">${escapeHtml(label)}</span><div class="profile-value">${escapeHtml(value)}</div></div>`).join("");

  const orders = data.orders || [];
  document.querySelector("#rep-orders-body").innerHTML = orders.length ? orders.map((order) => `
    <tr><td>${escapeHtml(order.order_number || "—")}</td><td>${escapeHtml(order.order_date || "—")}</td>
    <td>${escapeHtml(order.farm_name || "—")}</td><td>${escapeHtml(order.items.map((item) => item.product_name).join(", ") || "—")}</td>
    <td>${escapeHtml(order.items.reduce((quantity, item) => quantity + Number(item.quantity || 0), 0))}</td>
    <td>${formatCurrency(order.grand_total)}</td><td>${escapeHtml(order.workflow_status || order.status)}</td>
    <td><button class="button button-quiet" type="button" data-rep-open-order="${escapeHtml(order.id)}">View</button></td></tr>`).join("")
    : '<tr><td colspan="8">No orders match these filters.</td></tr>';

  const reports = data.dcr_reports || [];
  const dcrTotals = reports.reduce((totals, report) => ({
    visits: totals.visits + Number(report.visit_count || 0),
    distance: totals.distance + Number(report.distance_km || 0),
    allowance: totals.allowance + Number(report.daily_allowance || 0),
    travel: totals.travel + Number(report.total_travel || 0),
    hotel: totals.hotel + Number(report.hotel_expense || 0),
    expense: totals.expense + Number(report.total_expense || 0),
  }), { visits: 0, distance: 0, allowance: 0, travel: 0, hotel: 0, expense: 0 });
  document.querySelector("#rep-dcr-totals").innerHTML = [
    ["Visits", dcrTotals.visits],
    ["Distance", `${dcrTotals.distance.toFixed(2)} km`],
    ["Daily allowance", formatCurrency(dcrTotals.allowance)],
    ["Travel", formatCurrency(dcrTotals.travel)],
    ["Hotel", formatCurrency(dcrTotals.hotel)],
    ["Recorded expenses", formatCurrency(dcrTotals.expense)],
  ].map(([label, value]) => `<div><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`).join("");
  document.querySelector("#rep-dcr-body").innerHTML = reports.length ? reports.map((report) => `
    <tr><td>${escapeHtml(report.report_date)}</td><td>${escapeHtml(report.location || "—")}</td>
    <td>${escapeHtml(report.visit_count)}</td><td>${Number(report.distance_km || 0).toFixed(2)} km</td>
    <td>${formatCurrency(report.daily_allowance)}</td><td>${formatCurrency(report.total_travel)}</td>
    <td>${formatCurrency(report.hotel_expense)}</td><td>${formatCurrency(report.total_expense)}</td>
    <td>${escapeHtml(report.receipt_count)}</td>
    <td>${report.claim_id ? `<button class="text-button" type="button" data-rep-open-claim="${escapeHtml(report.claim_id)}">View Claim</button>` : "No claim"}</td>
    <td><button class="button button-quiet" type="button" data-rep-open-dcr="${escapeHtml(report.id)}">View Day</button></td></tr>`).join("")
    : '<tr><td colspan="11">No DCR records match these filters. Expense claims are shown separately.</td></tr>';

  const claims = data.claims || [];
  document.querySelector("#rep-claims-body").innerHTML = claims.length ? claims.map((claim) => `
    <tr><td>${escapeHtml(claim.claim_number)}</td><td>${escapeHtml(claim.claim_month)}/${escapeHtml(claim.claim_year)}</td>
    <td>${formatCurrency(claim.total_amount)}</td><td>${escapeHtml(claim.status)}</td>
    <td>${escapeHtml(claim.submitted_at || "Not submitted")}</td>
    <td><button class="button button-quiet" type="button" data-rep-view-claim="${escapeHtml(claim.id)}">Review Details</button></td></tr>`).join("")
    : '<tr><td colspan="6">No monthly expense claims for this representative and period.</td></tr>';

  const farmLocation = (farm) => [farm.locality, farm.city, farm.state].filter(Boolean).join(", ") || "—";
  document.querySelector("#rep-created-farms-body").innerHTML = data.created_farms.length ? data.created_farms.map((farm) => `
    <tr><td>${escapeHtml(farm.farm_name)}</td><td>${escapeHtml(farmLocation(farm))}</td><td>${escapeHtml((farm.created_at || "").slice(0, 10))}</td>
    <td><button class="button button-quiet" type="button" data-open-farm="${escapeHtml(farm.id)}">Open Farm</button></td></tr>`).join("")
    : '<tr><td colspan="4">No farms recorded as created by this representative.</td></tr>';
  document.querySelector("#rep-assigned-farms-body").innerHTML = data.assigned_farms.length ? data.assigned_farms.map((farm) => `
    <tr><td>${escapeHtml(farm.farm_name)}</td><td>${escapeHtml(farmLocation(farm))}</td><td>${escapeHtml((farm.assigned_at || "").slice(0, 10))}</td>
    <td><button class="button button-quiet" type="button" data-open-farm="${escapeHtml(farm.id)}">Open Farm</button></td></tr>`).join("")
    : '<tr><td colspan="4">No farms currently assigned.</td></tr>';
  document.querySelector("#rep-visits-body").innerHTML = data.visits.length ? data.visits.map((visit) => `
    <tr><td>${escapeHtml(visit.report_date)}</td><td>${escapeHtml(visit.farm_name || "—")}</td>
    <td>${escapeHtml(visit.products_discussed || "—")}</td><td>${escapeHtml(visit.distance_km)} km</td>
    <td>${formatCurrency(visit.travel_expense)}</td><td>${escapeHtml(visit.notes || "—")}</td>
    <td><button class="button button-quiet" type="button" data-rep-open-dcr="${escapeHtml(visit.dcr_report_id)}">Open DCR</button></td></tr>`).join("")
    : '<tr><td colspan="7">No visits have an authenticated visitor recorded for this representative.</td></tr>';

  const farmSelect = document.querySelector("#rep-orders-farm");
  const existingFarm = farmSelect.value;
  const farms = new Map();
  [...data.created_farms, ...data.assigned_farms, ...data.visits.filter((visit) => visit.farm_id), ...(data.order_farms || [])]
    .forEach((farm) => farms.set(farm.id || farm.farm_id, farm.farm_name));
  farmSelect.replaceChildren(new Option("All farms", ""));
  [...farms.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1]))).forEach(([id, name]) => {
    farmSelect.add(new Option(name, id));
  });
  if ([...farmSelect.options].some((option) => option.value === existingFarm)) farmSelect.value = existingFarm;
}

async function loadRepresentativeProfile() {
  if (!currentRepresentativeId) return;
  const requestId = ++representativeProfileRequestId;
  try {
    const data = await api(representativeProfileUrl());
    if (requestId !== representativeProfileRequestId) return;
    currentRepresentativeData = data;
    renderRepresentativeProfile(data);
  } catch (error) {
    if (requestId === representativeProfileRequestId) showToast(error.message);
  }
}

function selectRepresentativeTab(tab) {
  representativeTab = tab;
  document.querySelectorAll("[data-rep-tab]").forEach((button) => {
    const selected = button.dataset.repTab === tab;
    button.classList.toggle("active", selected);
    button.setAttribute("aria-selected", String(selected));
  });
  document.querySelectorAll("[data-rep-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.repPanel !== tab;
  });
}

async function showRepresentativeClaim(claimId, button) {
  const body = document.querySelector("#rep-claims-body");
  const currentRow = button.closest("tr");
  if (currentRow.nextElementSibling?.dataset.claimDetail === claimId) {
    currentRow.nextElementSibling.remove();
    return;
  }
  body.querySelectorAll("[data-claim-detail]").forEach((row) => row.remove());
  try {
    const { claim } = await api(`/api/expense-claims/${encodeURIComponent(claimId)}`);
    const row = document.createElement("tr");
    row.dataset.claimDetail = claimId;
    const lineRows = (claim.lines || []).map((line) => {
      const receipts = (line.receipts || []).map((receipt) => {
        const url = `/api/dcr/${encodeURIComponent(line.dcr_report_id)}/receipts/${encodeURIComponent(receipt.id)}`;
        return `<a href="${url}" target="_blank" rel="noopener">${escapeHtml(receipt.filename)}</a> · <a href="${url}?download=1">Download</a>`;
      }).join(", ");
      return `<li>${escapeHtml(line.report_date)} · ${formatCurrency(Number(line.daily_allowance) + Number(line.hotel_expense) + Number(line.travel_expense))}
      <button class="text-button" type="button" data-rep-open-dcr="${escapeHtml(line.dcr_report_id)}">Open DCR</button>
      ${receipts ? `<div>Receipts: ${receipts}</div>` : `<div>No receipts for this DCR.</div>`}</li>`;
    }).join("");
    const reviewRows = (claim.reviews || []).map((review) => `
      <li>${escapeHtml(review.reviewer_name || "Admin")} · ${escapeHtml(review.previous_status)} → ${escapeHtml(review.new_status)}
      · ${escapeHtml(review.created_at)}${review.remarks ? ` · ${escapeHtml(review.remarks)}` : ""}</li>`).join("");
    row.innerHTML = `<td colspan="6"><div class="rep-claim-detail">
      <strong>${escapeHtml(claim.claim_number)} · ${escapeHtml(claim.status)}</strong>
      <p>Claimed amount: ${formatCurrency(claim.total_amount)}. DCR entries and their receipts remain available independently.</p>
      <div><b>Included DCR days</b><ul>${lineRows || "<li>No DCR lines recorded.</li>"}</ul></div>
      <div><b>Approval history</b><ul>${reviewRows || "<li>No approval decisions recorded.</li>"}</ul></div>
    </div></td>`;
    currentRow.after(row);
  } catch (error) {
    showToast(error.message);
  }
}

function printRepresentativeDcr() {
  const reports = currentRepresentativeData?.dcr_reports || [];
  const representative = currentRepresentativeData?.representative;
  const rows = reports.map((report) => `
    <tr><td>${escapeHtml(report.report_date)}</td><td>${escapeHtml(report.location || "—")}</td>
    <td>${escapeHtml(report.visit_count)}</td><td>${Number(report.distance_km || 0).toFixed(2)} km</td>
    <td>${formatCurrency(report.daily_allowance)}</td><td>${formatCurrency(report.total_travel)}</td>
    <td>${formatCurrency(report.hotel_expense)}</td><td>${formatCurrency(report.total_expense)}</td></tr>`).join("");
  document.querySelector("#dcr-print-document").innerHTML = `
    <h1>Allygrin Pharma · Monthly DCR</h1>
    <p>${escapeHtml(representative?.full_name || "")} · ${escapeHtml(document.querySelector("#rep-dcr-month").selectedOptions[0]?.textContent || "All months")} ${escapeHtml(document.querySelector("#rep-dcr-year").value || "All years")}</p>
    <table><thead><tr><th>Date</th><th>Location</th><th>Visits</th><th>Distance</th><th>Allowance</th><th>Travel</th><th>Hotel</th><th>Total</th></tr></thead>
    <tbody>${rows || '<tr><td colspan="8">No DCR reports for this period.</td></tr>'}</tbody></table>`;
  document.body.classList.add("printing-dcr");
  window.print();
}

function initializeRepresentativeFilters() {
  const monthSelects = ["#rep-orders-month", "#rep-dcr-month", "#rep-claims-month"];
  for (const selector of monthSelects) {
    const select = document.querySelector(selector);
    for (let month = 1; month <= 12; month += 1) {
      select.add(new Option(new Date(2020, month - 1, 1).toLocaleString("en", { month: "long" }), String(month)));
    }
  }
  const currentYear = new Date().getFullYear();
  for (const selector of ["#rep-orders-year", "#rep-dcr-year", "#rep-claims-year"]) {
    const select = document.querySelector(selector);
    for (let year = currentYear + 1; year >= 1990; year -= 1) {
      select.add(new Option(String(year), String(year)));
    }
  }
  document.querySelector("#rep-dcr-month").value = String(new Date().getMonth() + 1);
  document.querySelector("#rep-dcr-year").value = String(currentYear);
  document.querySelector("#rep-claims-month").value = String(new Date().getMonth() + 1);
  document.querySelector("#rep-claims-year").value = String(currentYear);
}

async function loadAdminProducts() {
  try {
    const {products} = await api("/api/admin/products");
    const search = document.querySelector("#admin-product-search").value.trim().toLocaleLowerCase();
    const availability = document.querySelector("#admin-product-filter").value;
    const filtered = products.filter((product) =>
      (!search || [product.name, product.code, product.description, product.unit_of_measure].join(" ").toLocaleLowerCase().includes(search))
      && (!availability || product.availability_status === availability),
    );
    document.querySelector("#admin-products-body").innerHTML = filtered.length ? filtered.map((product) => `
      <tr data-product-row="${escapeHtml(product.id)}">
        <td>${escapeHtml(product.name)}</td><td>${escapeHtml(product.code || "—")}</td>
        <td>${escapeHtml(product.unit_of_measure || "—")}</td>
        <td>${product.unit_price == null ? "—" : formatCurrency(product.unit_price)}</td>
        <td>${product.gst_percent == null ? "—" : `${escapeHtml(product.gst_percent)}%`}</td>
        <td><select data-product-availability="${escapeHtml(product.id)}"><option ${product.availability_status==="Available"?"selected":""}>Available</option><option ${product.availability_status==="Unavailable"?"selected":""}>Unavailable</option></select></td>
        <td><button class="button button-quiet" type="button" data-edit-product="${escapeHtml(product.id)}">Edit</button></td>
      </tr>`).join("") : '<tr><td colspan="7">No products configured.</td></tr>';
  } catch (error) {
    showToast(error.message);
  }
}

async function loadClaims() {
  const monthSelect = document.querySelector("#claim-month");
  const yearSelect = document.querySelector("#claim-year");
  if (!monthSelect.options.length) {
    for (let month=1; month<=12; month++) {
      monthSelect.add(new Option(new Date(2020, month-1, 1).toLocaleString("en", {month:"long"}), String(month)));
    }
    const currentYear = new Date().getFullYear();
    for (let year=currentYear; year>=currentYear-3; year--) yearSelect.add(new Option(String(year), String(year)));
  }
  monthSelect.value = String(new Date().getMonth()+1);
  yearSelect.value = String(new Date().getFullYear());
  try {
    const {claims} = await api("/api/expense-claims");
    document.querySelector("#claims-history-body").innerHTML = claims.length ? claims.map((claim) => {
      const action = currentUser?.role==="ADMIN" && claim.status==="Pending Admin Review"
        ? `<select data-claim-decision="${escapeHtml(claim.id)}"><option>Approved</option><option>Rejected</option><option>Returned for Correction</option></select><button class="button button-quiet" type="button" data-review-claim="${escapeHtml(claim.id)}">Review</button>`
        : "—";
      return `<tr><td>${escapeHtml(claim.claim_number)}</td><td>${escapeHtml(claim.full_name || "Not Recorded")}${claim.employee_id ? `<small>${escapeHtml(claim.employee_id)}</small>` : ""}</td><td>${escapeHtml(claim.claim_month)}/${escapeHtml(claim.claim_year)}</td><td>${formatCurrency(claim.total_amount)}</td><td>${escapeHtml(claim.status)}</td><td>${action}</td></tr>`;
    }).join("") : '<tr><td colspan="6">No monthly claims.</td></tr>';
  } catch (error) {
    showToast(error.message);
  }
}

async function generateMonthlyClaim(submitted=false) {
  const month = Number(document.querySelector("#claim-month").value);
  const year = Number(document.querySelector("#claim-year").value);
  try {
    const {claim} = await api("/api/expense-claims",{method:"POST",body:JSON.stringify({month,year,submitted})});
    document.querySelector("#claim-preview").innerHTML = `
      <div class="order-detail-grid">
        <div><span class="profile-label">Claim Month</span><div class="profile-value">${month}/${year}</div></div>
        <div><span class="profile-label">Daily Allowance</span><div class="profile-value">${formatCurrency(claim.daily_allowance)}</div></div>
        <div><span class="profile-label">Hotel Expense</span><div class="profile-value">${formatCurrency(claim.hotel_expense)}</div></div>
        <div><span class="profile-label">Travel Expense</span><div class="profile-value">${formatCurrency(claim.travel_expense)}</div></div>
        <div><span class="profile-label">Total Claim</span><div class="profile-value">${formatCurrency(claim.total_amount)}</div></div>
        <div><span class="profile-label">Status</span><div class="profile-value">${escapeHtml(claim.status)}</div></div>
      </div>`;
    document.querySelector("#submit-monthly-claim").hidden = !["Draft","Returned for Correction"].includes(claim.status);
    await loadClaims();
  } catch (error) {
    showToast(error.message);
  }
}

async function loadAccountsData() {
  try {
    const [{ orders }, { expenses }] = await Promise.all([api("/api/orders"), api("/api/expenses")]);
    document.querySelector("#accounts-orders-body").innerHTML = orders.map((order) => `
      <tr data-account-order="${escapeHtml(order.id)}"><td>${escapeHtml(order.order_number)}</td><td>${escapeHtml(order.farm_name || "—")}</td><td>${escapeHtml(order.creator_name || "Not Recorded")}${order.creator_employee_id ? `<small>${escapeHtml(order.creator_employee_id)}</small>` : ""}</td><td>${formatCurrency(order.grand_total)}</td>
      <td><select data-order-status="${escapeHtml(order.id)}">${["Order Placed","Under Review","Approved","Processing","Ready for Dispatch","Dispatched","Delivered","On Hold","Rejected","Cancelled"].map((status) => `<option ${order.workflow_status===status?"selected":""}>${status}</option>`).join("")}</select></td>
      <td><button class="button button-quiet" type="button" data-save-order-status="${escapeHtml(order.id)}">Update</button></td></tr>`).join("");
    document.querySelector("#accounts-expenses-body").innerHTML = expenses.map((report) => `
      <tr><td>${escapeHtml(report.report_date)}</td><td>${escapeHtml(report.location || "—")}</td><td>${escapeHtml(report.sales_rep_name || "Not Recorded")}${report.sales_rep_employee_id ? `<small>${escapeHtml(report.sales_rep_employee_id)}</small>` : ""}</td><td>${formatCurrency(report.total_expense)}</td>
      <td><select data-expense-status="${escapeHtml(report.id)}"><option ${report.expense_review_status==="Pending Review"?"selected":""}>Pending Review</option><option ${report.expense_review_status==="Approved"?"selected":""}>Approved</option><option ${report.expense_review_status==="Rejected"?"selected":""}>Rejected</option><option ${report.expense_review_status==="Requires Clarification"?"selected":""}>Requires Clarification</option></select></td>
      <td><button class="button button-quiet" type="button" data-save-expense="${escapeHtml(report.id)}">Review</button></td></tr>`).join("");
  } catch (error) {
    showToast(error.message);
  }
}

async function checkAuthentication() {
  try {
    const data = await api("/api/auth/me");
    authLegacyMode = Boolean(data.legacy);
    currentUser = data.user || null;
  } catch (error) {
    authLegacyMode = false;
    currentUser = null;
  }
  if (!authLegacyMode && !currentUser) {
    configureRoleNavigation(null);
    document.querySelector("#auth-overlay").hidden = false;
    return false;
  }
  configureRoleNavigation(currentUser);
  document.querySelector("#auth-overlay").hidden = true;
  if (currentUser) await loadNotifications();
  return true;
}

document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventEvent?.();
  event.preventDefault();
  authError("");
  try {
    const payload = await api("/api/auth/login", { method:"POST", body: JSON.stringify({ email: document.querySelector("#login-email").value, password: document.querySelector("#login-password").value }) });
    currentUser = payload.user;
    document.querySelector("#auth-overlay").hidden = true;
    configureRoleNavigation(currentUser);
    await loadNotifications();
    setPage(currentUser.role === "ADMIN" ? "admin" : currentUser.role === "ACCOUNTS" ? "accounts" : "home");
  } catch (error) {
    authError(error.message);
  }
});

document.querySelector("#register-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  authError("");
  const payload = Object.fromEntries(new FormData(event.currentTarget).entries());
  try {
    const result = await api("/api/auth/register", { method:"POST", body: JSON.stringify(payload) });
    showToast(result.message);
    event.currentTarget.reset();
    event.currentTarget.hidden = true;
    document.querySelector("#login-form").hidden = false;
  } catch (error) {
    authError(error.message);
  }
});

document.querySelector("#show-register-button").addEventListener("click", () => {
  document.querySelector("#login-form").hidden = true;
  document.querySelector("#register-form").hidden = false;
  authError("");
});
document.querySelector("#show-login-button").addEventListener("click", () => {
  document.querySelector("#register-form").hidden = true;
  document.querySelector("#login-form").hidden = false;
  authError("");
});
document.querySelector("#forgot-password-button").addEventListener("click", async () => {
  const email = window.prompt("Enter your registered email address:");
  if (!email) return;
  try {
    const result = await api("/api/auth/forgot", { method:"POST", body: JSON.stringify({email}) });
    if (result.reset_token) {
      const token = window.prompt("Reset token (demo/setup verification):");
      if (!token) return;
      const password = window.prompt("Enter a new password (at least 8 characters):");
      if (!password) return;
      await api("/api/auth/reset", { method:"POST", body: JSON.stringify({token, password, confirm_password: password}) });
      showToast("Password reset successfully.");
    } else {
      showToast(result.message);
    }
  } catch (error) {
    authError(error.message);
  }
});
document.querySelector("#logout-button").addEventListener("click", async () => {
  await api("/api/auth/logout", {method:"POST", body:"{}"});
  location.reload();
});
document.querySelector("#notification-button").addEventListener("click", () => {
  document.querySelector("#notification-overlay").hidden = false;
  loadNotifications();
});
document.querySelector("#close-notifications").addEventListener("click", () => {
  document.querySelector("#notification-overlay").hidden = true;
});

document.querySelector("#admin-product-search").addEventListener("input", loadAdminProducts);
document.querySelector("#admin-product-filter").addEventListener("change", loadAdminProducts);
document.querySelector("#add-product-button").addEventListener("click", async () => {
  const name = window.prompt("Product name:");
  if (!name) return;
  const code = window.prompt("Product code (optional):") || "";
  const description = window.prompt("Product description (optional):") || "";
  const unit = window.prompt("Unit of measurement (optional):") || "";
  const price = window.prompt("Unit price (optional, leave blank if unset):");
  const gst = window.prompt("GST percentage (optional, leave blank if unset):");
  try {
    await api("/api/admin/products",{method:"POST",body:JSON.stringify({
      name,code,unit_of_measure:unit,description,
      unit_price:price === null || price.trim()==="" ? null : price,
      gst_percent:gst === null || gst.trim()==="" ? null : gst,
      availability_status:"Available",
    })});
    showToast("Product added.");
    loadAdminProducts();
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#admin-products-body").addEventListener("change", async (event) => {
  const select = event.target.closest("[data-product-availability]");
  if (!select) return;
  try {
    await api(`/api/admin/products/${encodeURIComponent(select.dataset.productAvailability)}`,{method:"PUT",body:JSON.stringify({availability_status:select.value})});
    showToast("Product availability updated.");
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#admin-products-body").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-edit-product]");
  if (!button) return;
  const row = button.closest("[data-product-row]");
  const cells = row.querySelectorAll("td");
  const name = window.prompt("Product name:", cells[0].textContent.trim());
  if (name === null) return;
  const code = window.prompt("Product code:", cells[1].textContent.trim()==="—" ? "" : cells[1].textContent.trim());
  const unit = window.prompt("Unit of measurement:", cells[2].textContent.trim()==="—" ? "" : cells[2].textContent.trim());
  const priceText = window.prompt("Unit price:", cells[3].textContent.trim()==="—" ? "" : cells[3].textContent.trim().replace(/[₹,]/g,""));
  const gstText = window.prompt("GST percentage:", cells[4].textContent.trim()==="—" ? "" : cells[4].textContent.trim().replace("%",""));
  try {
    await api(`/api/admin/products/${encodeURIComponent(button.dataset.editProduct)}`,{method:"PUT",body:JSON.stringify({
      name,code,unit_of_measure:unit,
      unit_price:priceText === null || priceText.trim()==="" ? null : priceText,
      gst_percent:gstText === null || gstText.trim()==="" ? null : gstText,
    })});
    showToast("Product updated.");
    loadAdminProducts();
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#admin-users-body").addEventListener("change", async (event) => {
  const roleSelect = event.target.closest("[data-user-role]");
  if (!roleSelect) return;
  try {
    await api(`/api/admin/users/${encodeURIComponent(roleSelect.dataset.userRole)}/role`, {method:"PUT", body: JSON.stringify({role:roleSelect.value})});
    showToast("User role updated.");
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#admin-users-body").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-user-status]");
  if (!button) return;
  try {
    await api(`/api/admin/users/${encodeURIComponent(button.dataset.userStatus)}/status`, {method:"PUT", body: JSON.stringify({status:button.dataset.status})});
    showToast("Account status updated.");
    loadAdminUsers();
  } catch (error) {
    showToast(error.message);
  }
});
for (const selector of ["#rep-search", "#rep-status-filter", "#rep-joined-from", "#rep-joined-to"]) {
  document.querySelector(selector).addEventListener(
    selector === "#rep-search" ? "input" : "change",
    renderAdminRepresentatives,
  );
}
document.querySelector("#admin-representatives-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-representative]");
  if (button) openRepresentativeProfile(button.dataset.openRepresentative);
});
document.querySelector("#back-to-representatives").addEventListener("click", () => setPage("representatives"));
document.querySelectorAll("[data-rep-tab]").forEach((button) => {
  button.addEventListener("click", () => selectRepresentativeTab(button.dataset.repTab));
});
for (const selector of [
  "#rep-orders-month", "#rep-orders-year", "#rep-orders-from", "#rep-orders-to",
  "#rep-orders-farm", "#rep-orders-status", "#rep-dcr-month", "#rep-dcr-year",
  "#rep-dcr-from", "#rep-dcr-to", "#rep-claims-month", "#rep-claims-year",
]) {
  document.querySelector(selector).addEventListener("change", loadRepresentativeProfile);
}
document.querySelector("#rep-dcr-print").addEventListener("click", printRepresentativeDcr);
document.querySelector("#rep-orders-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-open-order]");
  if (button) openOrderDetails(button.dataset.repOpenOrder);
});
document.querySelector("#rep-dcr-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-open-dcr]");
  if (button) openDcrReport(button.dataset.repOpenDcr);
});
document.querySelector("#rep-dcr-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-open-claim]");
  if (!button) return;
  const report = currentRepresentativeData?.dcr_reports.find((item) => item.claim_id === button.dataset.repOpenClaim);
  if (report?.claim_month && report?.claim_year) {
    document.querySelector("#rep-claims-month").value = String(report.claim_month);
    document.querySelector("#rep-claims-year").value = String(report.claim_year);
  }
  selectRepresentativeTab("claims");
  loadRepresentativeProfile();
});
document.querySelector("#rep-visits-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-open-dcr]");
  if (button) openDcrReport(button.dataset.repOpenDcr);
});
document.querySelector("#rep-claims-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-view-claim]");
  if (button) showRepresentativeClaim(button.dataset.repViewClaim, button);
});
document.querySelector("#rep-claims-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-rep-open-dcr]");
  if (button) openDcrReport(button.dataset.repOpenDcr);
});
document.querySelector("#representative-profile-page").addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-farm]");
  if (button) openProfile(button.dataset.openFarm);
});
document.querySelector("#accounts-orders-body").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-save-order-status]");
  if (!button) return;
  const row = button.closest("tr");
  const status = row.querySelector("[data-order-status]").value;
  let remarks = "";
  if (["On Hold","Rejected","Cancelled"].includes(status)) remarks = window.prompt("Enter remarks (required):") || "";
  try {
    await api(`/api/orders/${encodeURIComponent(button.dataset.saveOrderStatus)}/status`, {method:"PUT", body: JSON.stringify({status, remarks})});
    showToast("Order status updated.");
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#generate-monthly-claim").addEventListener("click", () => generateMonthlyClaim(false));
document.querySelector("#submit-monthly-claim").addEventListener("click", () => generateMonthlyClaim(true));
document.querySelector("#claims-history-body").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-review-claim]");
  if (!button) return;
  const row = button.closest("tr");
  const decision = row.querySelector("[data-claim-decision]").value;
  let remarks = "";
  if (decision==="Rejected" || decision==="Returned for Correction") remarks = window.prompt("Enter remarks (required):") || "";
  try {
    await api(`/api/expense-claims/${encodeURIComponent(button.dataset.reviewClaim)}/review`,{method:"PUT",body:JSON.stringify({decision,remarks})});
    showToast("Expense claim review saved.");
    loadClaims();
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#accounts-expenses-body").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-save-expense]");
  if (!button) return;
  const row = button.closest("tr");
  const decision = row.querySelector("[data-expense-status]").value;
  let remarks = "";
  if (["Rejected","Requires Clarification"].includes(decision)) remarks = window.prompt("Enter remarks (required):") || "";
  try {
    await api(`/api/dcr/${encodeURIComponent(button.dataset.saveExpense)}/review`, {method:"PUT", body: JSON.stringify({decision, remarks})});
    showToast("Expense review saved.");
  } catch (error) {
    showToast(error.message);
  }
});
document.querySelector("#notification-list").addEventListener("click", async (event) => {
  const item = event.target.closest("[data-notification]");
  if (!item) return;
  await api(`/api/notifications/${encodeURIComponent(item.dataset.notification)}/read`, {method:"PUT", body:"{}"});
  if (item.dataset.link === "order" && item.dataset.linkId) {
    document.querySelector("#notification-overlay").hidden = true;
    openOrderDetails(item.dataset.linkId);
  }
  loadNotifications();
});

(async function initialize() {
  const authenticated = await checkAuthentication();
  if (!authenticated) return;
  initializeRepresentativeFilters();
  document.querySelector("#dcr-date").value = todayIsoDate();
  document.querySelector("#dcr-month").value = String(new Date().getMonth() + 1);
  document.querySelector("#dcr-visits").replaceChildren(createDcrVisit(), createDcrVisit());
  computeDcrTotals();
  await loadDcrSetup();
  await loadDcrYears();
  document.querySelector("#dcr-year").value = String(new Date().getFullYear());
  await loadDcrMonthlySummary();
  const orderDateInput = document.querySelector("#order-date");
  orderDateInput.value = new Date().toISOString().slice(0, 10);
  document.querySelector("#order-number").value = "ORD-" + new Date().getFullYear() + "-0001";
  document.querySelector("#order-items-body").replaceChildren();
  clearAddressDropdowns();
  await loadProducts();
  addProductRow();
  await loadFarmsForOrder();
  await loadDirectory();
  setPage(currentUser?.role === "ADMIN" ? "admin" : currentUser?.role === "ACCOUNTS" ? "accounts" : "home");
})();
