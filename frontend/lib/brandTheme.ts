/** Shared deterministic tokens. Keep stored company colors intact; choose readable ink. */
const hex=/^#[0-9a-fA-F]{6}$/;
export function safeColor(value:unknown,fallback:string):string{
  return typeof value==="string"&&hex.test(value)?value.toUpperCase():fallback;
}
export function luminance(color:string):number{
  const value=safeColor(color,"#000000");
  const channels=[1,3,5].map(i=>parseInt(value.slice(i,i+2),16)/255)
    .map(v=>v<=0.04045?v/12.92:Math.pow((v+0.055)/1.055,2.4));
  return channels[0]*0.2126+channels[1]*0.7152+channels[2]*0.0722;
}
export function contrast(a:string,b:string):number{
  const x=luminance(a),y=luminance(b);
  return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);
}
export function readableInk(background:string):string{
  return contrast(background,"#FFFFFF")>=contrast(background,"#000000")?"#FFFFFF":"#000000";
}
export function themeTokens(brand:{portal_accent?:string;portal_sidebar?:string;portal_highlight?:string}|null){
  const accent=safeColor(brand?.portal_accent,"#0E827D"),sidebar=safeColor(brand?.portal_sidebar,"#15263A"),gold=safeColor(brand?.portal_highlight,"#EAC280");
  return {"--brand-accent":accent,"--brand-sidebar":sidebar,"--brand-gold":gold,
    "--brand-accent-foreground":readableInk(accent),"--brand-sidebar-foreground":readableInk(sidebar),
    "--brand-gold-foreground":readableInk(gold)};
}
