/* Калькулятор «брутто → на руки» (/kalkulator-zarplaty/). Формули — ті самі, що в sections.py (netto): змінювати разом.
   Скрипт підставляє лише числа, усі підписи — у HTML (щоб працювали переклади). */
(function(){
  var f=document.getElementById("nk"); if(!f) return;
  var CUR={PL:"zł",CZ:"Kč",LT:"€",SK:"€"}, DEF={PL:[32.3,168,4950],CZ:[165,168,24900],LT:[8,168,1245],SK:[6.5,168,972]};
  var MIN={PL:4950,CZ:24900,LT:1245,SK:972};
  var q=function(s){ return f.querySelector(s); }, all=function(s){ return [].slice.call(f.querySelectorAll(s)); };
  var r2=function(x){ return Math.round(x*100+1e-6)/100; }, up=function(x){ return Math.ceil(r2(x)-1e-9); }, fl=function(x){ return Math.floor(x*100+1e-6)/100; };
  var on=function(n){ return q('[name="'+n+'"]').checked; }, pick=function(n){ return q('[name="'+n+'"]:checked').value; };
  var kids=function(n){ return +q('[name="'+n+'"]').value||0; };
  var num=function(el){ var x=parseFloat(String(el.value).replace(/\s/g,"").replace(",",".")); return isFinite(x)&&x>0?x:0; };
  function netto(c,g){
    var soc=0,med=0,tax=0,bonus=0,high=false;
    if(c==="PL"){
      var z=pick("pl-t")==="zlec", stud=z&&on("pl-stud"), young=on("pl-u26")||stud, sick=!z||on("pl-sick");
      if(!stud){ soc=r2(r2(g*0.0976)+r2(g*0.015)+(sick?r2(g*0.0245):0)); med=r2((g-soc)*0.09); }
      var b=Math.max(0,Math.round(g-soc-(z?r2((g-soc)*0.2):250)+1e-9));
      if(!young) tax=Math.max(0,Math.round(b*0.12-(on("pl-pit2")?300:0)+1e-9));
      high=young?g*12>85528:b*12>120000;
    } else if(c==="CZ"){
      soc=up(g*0.071); med=up(g*0.045);
      var t=r2(g*0.15), k=kids("cz-k"), kb=[0,1267,3127,5447][k];
      if(on("cz-pr")){ t=Math.max(0,t-2570); if(kb>t){ bonus=g>=12450&&kb-t>=50?kb-t:0; t=0; } else t-=kb; }
      tax=Math.round(t); bonus=Math.round(bonus); high=g>154989;
    } else if(c==="LT"){
      soc=r2(g*0.1252); med=r2(g*0.0698);
      var npd=g<=1245?747:Math.max(0,747-0.49*(g-1245));
      tax=r2(Math.max(0,g-npd)*0.2); high=g>6900;
    } else {
      soc=r2(fl(g*0.04)+fl(g*0.014)+fl(g*0.03)+fl(g*0.01)); med=fl(g*0.05);
      var base=g-soc-med;
      tax=r2(Math.max(0,base-(on("sk-pr")?516.64:0))*0.19); bonus=on("sk-pr")?kids("sk-k1")*100+kids("sk-k2")*50:0; high=base*12>27101.2;
    }
    return {soc:soc,med:med,tax:tax,bonus:bonus,net:r2(g-soc-med-tax+bonus),high:high};
  }
  window.VDALO_NETTO=netto;
  var loc={uk:"uk-UA",ru:"ru-RU",en:"en-GB",pl:"pl-PL"}[window.VDALO_LANG||"uk"];
  var fm=function(x,c){ return x.toLocaleString(loc,{minimumFractionDigits:2,maximumFractionDigits:2})+" "+CUR[c]; };
  function draw(){
    var c=pick("c"), hr=pick("m")==="h", h=num(q("#nk-h")), g=r2(hr?num(q("#nk-r"))*h:num(q("#nk-g")));
    all("[data-c]").forEach(function(e){ e.hidden=e.getAttribute("data-c").split(" ").indexOf(c)<0; });
    all("[data-m]").forEach(function(e){ e.hidden=e.getAttribute("data-m")!==(hr?"h":"g"); });
    all("[data-cur]").forEach(function(e){ e.textContent=CUR[c]; });
    var z=pick("pl-t")==="zlec"; q("#nk-zl").hidden=!z;
    var x=netto(c,g), put=function(id,v){ document.getElementById(id).textContent=v; };
    put("nk-o-g",fm(g,c)); put("nk-o-s","− "+fm(x.soc,c)); put("nk-o-m","− "+fm(x.med,c)); put("nk-o-t","− "+fm(x.tax,c));
    put("nk-o-b","+ "+fm(x.bonus,c)); q("#nk-rb").hidden=!x.bonus; put("nk-o-n",fm(x.net,c));
    q("#nk-rh").hidden=!(hr&&h); if(hr&&h) put("nk-o-h",fm(x.net/h,c));
    q("#nk-low").hidden=!(g>0&&g<MIN[c]); q("#nk-high").hidden=!x.high;
  }
  all('[name="c"]').forEach(function(e){ e.addEventListener("change",function(){ var d=DEF[pick("c")]; q("#nk-r").value=d[0]; q("#nk-h").value=d[1]; q("#nk-g").value=d[2]; }); });
  f.addEventListener("input",draw); f.addEventListener("change",draw); f.addEventListener("submit",function(e){ e.preventDefault(); });
  /* адреса може нести умови вакансії: #c=PL&t=zlec&r=38.8&h=168 або #c=LT&g=1300 (посилання — calc_link у build.py) */
  function fromUrl(){
    var get=function(k){ var m=new RegExp("[?&#]"+k+"=([\\w.]+)").exec(location.href); return m?m[1]:""; };
    var c=get("c"), rb=CUR[c]&&q('[name="c"][value="'+c+'"]'); if(!rb) return;
    rb.checked=true; rb.dispatchEvent(new Event("change",{bubbles:true}));
    var t=get("t"), r=+get("r"), h=+get("h"), g=+get("g");
    if(t==="zlec"||t==="prac") q('[name="pl-t"][value="'+t+'"]').checked=true;
    if(r>0){ q('[name="m"][value="h"]').checked=true; q("#nk-r").value=r; if(h>0) q("#nk-h").value=h; }
    else if(g>0){ q('[name="m"][value="g"]').checked=true; q("#nk-g").value=g; }
  }
  fromUrl(); addEventListener("hashchange",function(){ fromUrl(); draw(); });
  draw();
})();
