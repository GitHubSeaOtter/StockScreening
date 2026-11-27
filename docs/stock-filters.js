(function(root,factory){if(typeof module==='object'&&module.exports)module.exports=factory();else root.StockFilters=factory();})(typeof self!=='undefined'?self:this,function(){
  function normalize(value){return String(value??'').normalize('NFKC').toLocaleLowerCase().replace(/[\u3041-\u3096]/g,c=>String.fromCharCode(c.charCodeAt(0)+0x60)).replace(/\s+/g,'');}
  function matches(stock,query){
    const terms=String(query||'').normalize('NFKC').trim().split(/\s+/).filter(Boolean);
    const haystack=normalize([stock.code,stock.name,stock.ticker||((stock.markets||['jpx']).includes('jpx')?stock.code+'.T':stock.code)].join(' '));
    return terms.every(term=>haystack.includes(normalize(term)));
  }
  function inNisa(stock,scope){return scope==='growth'?stock.nisa_growth===true:scope==='tsumitate'?stock.nisa_tsumitate===true:true;}
  return {normalize,matches,inNisa};
});
