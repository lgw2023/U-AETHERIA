(() => {
  "use strict";
  const avatar = document.getElementById("avatar");
  const stage = document.getElementById("stage");
  const stageMeta = document.getElementById("stageMeta");
  const expressionLabel = document.getElementById("expressionLabel");
  const motionLabel = document.getElementById("motionLabel");
  const scale = document.getElementById("scale");
  const scaleValue = document.getElementById("scaleValue");
  const labels = {
    expression: {smile:"自然微笑",calm:"平静",surprise:"惊讶",shy:"害羞",pout:"鼓腮",laugh:"闭眼轻笑",serious:"认真",sad:"委屈"},
    motion: {idle:"待机",work:"工作",wait:"等待",walk:"行走",read:"阅读",rest:"休闲"},
    outfit: {base:"基础装",work:"工作装",casual:"休闲装"}
  };
  const state = {expression:"smile",motion:"idle",outfit:"base",reduceMotion:false};
  function render() {
    avatar.className = ["avatar",state.motion === "walk" ? "walk" : state.motion,state.outfit === "base" ? "outfit-base" : "outfit-"+state.outfit,"expression-"+state.expression].join(" ");
    if(state.reduceMotion) avatar.style.animation = "none"; else avatar.style.animation = "";
    avatar.style.height = (88 * Number(scale.value) / 100) + "%";
    expressionLabel.textContent = labels.expression[state.expression];
    motionLabel.textContent = state.reduceMotion ? "减少动态 · 静态姿态" : ({
      idle:"轻微呼吸 · 待机循环",work:"小幅前倾 · 工作节奏",wait:"保持姿势 · 等待用户",walk:"左右重心交替 · 行走示意",read:"视线下移 · 阅读示意",rest:"轻微侧倾 · 休闲节奏"
    })[state.motion];
    stageMeta.textContent = labels.motion[state.motion] + " · " + labels.outfit[state.outfit];
    document.querySelectorAll("[data-expression]").forEach(b=>b.classList.toggle("active",b.dataset.expression===state.expression));
    document.querySelectorAll("[data-motion]").forEach(b=>b.classList.toggle("active",b.dataset.motion===state.motion));
    document.querySelectorAll("[data-outfit]").forEach(b=>b.classList.toggle("active",b.dataset.outfit===state.outfit));
  }
  document.getElementById("expressions").addEventListener("click",e=>{
    const b=e.target.closest("[data-expression]"); if(!b)return; state.expression=b.dataset.expression; render();
  });
  document.getElementById("motions").addEventListener("click",e=>{
    const b=e.target.closest("[data-motion]"); if(!b)return; state.motion=b.dataset.motion; render();
  });
  document.getElementById("outfits").addEventListener("click",e=>{
    const b=e.target.closest("[data-outfit]"); if(!b)return; state.outfit=b.dataset.outfit; render();
  });
  scale.addEventListener("input",()=>{scaleValue.value=scale.value+"%";render();});
  document.getElementById("safeArea").addEventListener("change",e=>stage.classList.toggle("safe-hidden",!e.target.checked));
  document.getElementById("reduceMotion").addEventListener("change",e=>{state.reduceMotion=e.target.checked;stage.classList.toggle("reduce-motion",state.reduceMotion);render();});
  if(window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    state.reduceMotion=true; document.getElementById("reduceMotion").checked=true; stage.classList.add("reduce-motion");
  }
  render();
})();