"use strict";
const hosts = ["claude.ai", "www.claude.ai", "api.claude.ai", "claude.com", "www.claude.com", "platform.claude.com", "console.claude.com", "anthropic.com", "www.anthropic.com", "api.anthropic.com", "console.anthropic.com", "platform.anthropic.com"];
const firefox = typeof browser !== "undefined" && typeof browser.runtime.getBrowserInfo === "function";
const api = firefox ? browser : chrome;
const options = firefox ? {hostnames: hosts} : {origins: hosts.flatMap(h => [`https://${h}`, `http://${h}`])};
const types = firefox ? {cookies:true,localStorage:true,indexedDB:true} : {cookies:true,localStorage:true,indexedDB:true,serviceWorkers:true,cacheStorage:true};
const elem = id => document.getElementById(id);
elem("begin").onclick = () => { elem("begin").hidden = true; elem("confirm").hidden = false; elem("cancel").focus(); };
elem("cancel").onclick = () => { elem("confirm").hidden = true; elem("begin").hidden = false; elem("begin").focus(); };
elem("execute").onclick = async () => {
  elem("execute").disabled = elem("cancel").disabled = true;
  elem("status").textContent = "正在清理，请保持此弹窗打开…";
  try {
    await api.browsingData.remove(options, types);
    elem("status").textContent = "浏览器已完成清理请求。重新打开 Claude 可检查登录是否已退出。";
  } catch {
    elem("status").textContent = "未能确认清理完成。请到浏览器设置手动清理。";
  } finally { elem("confirm").hidden = true; }
};
