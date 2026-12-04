import { useEffect, useState } from "preact/hooks";

const KEY = "vira-active-org";
const EVENT = "vira-org-change";

export function getActiveOrganizationId(): string {
  return localStorage.getItem(KEY) || "";
}

export function setActiveOrganization(id: string): void {
  if (id) localStorage.setItem(KEY, id);
  else localStorage.removeItem(KEY);
  window.dispatchEvent(new CustomEvent(EVENT));
}

export function useActiveOrganization(): string {
  const [value, setValue] = useState(getActiveOrganizationId());
  useEffect(() => {
    const update = () => setValue(getActiveOrganizationId());
    window.addEventListener(EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, []);
  return value;
}
