// Remove legacy local commercial data on this origin, not appearance preferences.
(()=>{try{for(const k of ['vynt-widget-fav','vynt-widget-radarform','vynt-widget-sellform'])localStorage.removeItem(k)}catch{};document.querySelector('.b1-skip')?.addEventListener('click',()=>document.getElementById('catalogtitle')?.focus());})();
