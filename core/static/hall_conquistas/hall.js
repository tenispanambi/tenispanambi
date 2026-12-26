(() => {
 "use strict";
 const root = document.querySelector('[data-ach]');
 if (!root) return;
 const tabButtons = [...root.querySelectorAll('[data-ach-group]')];
 const medals = [...root.querySelectorAll('[data-ach-medal]')];
 const grid = root.querySelector('[data-ach-players]');
 const players = [...grid.querySelectorAll('[data-ach-player]')];
 const input = root.querySelector('[data-ach-search]');
 const sort = root.querySelector('[data-ach-sort]');
 const activeBar = root.querySelector('[data-ach-active]');
 const activeLabel = root.querySelector('[data-ach-active-label]');
 const count = root.querySelector('[data-ach-count]');
 const empty = root.querySelector('[data-ach-empty]');
 const norm = s => (s || '').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
 let group = 'all', badge = '';
 function update(){
   tabButtons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.achGroup === group)));
   medals.forEach(b => {
     b.hidden = group !== 'all' && b.dataset.group !== group;
     b.setAttribute('aria-pressed', String(b.dataset.achMedal === badge));
   });
   const chosen = medals.find(b => b.dataset.achMedal === badge);
   activeBar.hidden = !chosen && group === 'all';
   if(chosen) activeLabel.textContent = 'Conquista: ' + chosen.querySelector('.ach-medal-data span').textContent;
   else if(group !== 'all') activeLabel.textContent = 'Categoria: ' + tabButtons.find(b=>b.dataset.achGroup === group).textContent;
   const key = sort.value, q = norm(input.value);
   const ordered = [...players].sort((a,b) => {
     const cmp = key === 'rank' ? Number(a.dataset.rank)-Number(b.dataset.rank) :
       key === 'nome' ? norm(a.dataset.nome).localeCompare(norm(b.dataset.nome),'pt-BR') :
       Number(b.dataset[key])-Number(a.dataset[key]);
     return cmp || Number(a.dataset.rank)-Number(b.dataset.rank);
   });
   const fragment = document.createDocumentFragment();
   let matches = 0;
   ordered.forEach(p => {
     const visible = norm(p.dataset.nome).includes(q) &&
       (group === 'all' || p.dataset.grupos.split(/\s+/).includes(group)) &&
       (!badge || p.dataset.selos.split(/\s+/).includes(badge));
     p.hidden = !visible; if(visible) matches++;
     fragment.appendChild(p);
   });
   grid.appendChild(fragment);
   count.textContent = matches + (matches === 1 ? ' atleta com conquistas' : ' atletas com conquistas');
   empty.hidden = matches !== 0;
 }
 tabButtons.forEach(b => b.addEventListener('click', () => { group=b.dataset.achGroup; badge='';update(); }));
 medals.forEach(b => b.addEventListener('click', () => {
   badge=badge === b.dataset.achMedal ? '' : b.dataset.achMedal;update();
 }));
 root.querySelector('[data-ach-clear]').addEventListener('click', () => {group='all';badge='';update();});
 input.addEventListener('input',update);
 sort.addEventListener('change',update);
 update();
})();
