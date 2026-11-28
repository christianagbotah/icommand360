// Modern Ghana operational dates use UTC+00:00 year-round.
export const GHANA_ZONE="Africa/Accra";
export function ghanaInputToUtc(value:string):string|null{
  if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,3})?)?$/.test(value))return null;
  const date=new Date(value+"Z");
  if(!Number.isFinite(date.getTime()))return null;
  const iso=date.toISOString();
  const normalized=value.length===16?value+":00.000":value.length===19?value+".000":value.padEnd(23,"0");
  if(iso.slice(0,23)!==normalized||date.getUTCFullYear()<1970)return null;
  return iso;
}
export function ghanaInput(value:string):string{
  if(!/(?:Z|[+-]\d{2}:\d{2})$/.test(value))return "";
  const stamp=new Date(value);
  if(!Number.isFinite(stamp.getTime()))return "";
  return stamp.toISOString().slice(0,16);
}
export function formatMoney(value:string|number|null|undefined,currency="GHS"):string{
  if(value===null||value===undefined||value==="")return "—";
  const raw=typeof value==="number"?(Number.isFinite(value)&&Math.abs(value)<1e15?value.toFixed(2):""):value.trim();
  const match=/^(-?)(\d{1,18})(?:\.(\d{1,2}))?$/.exec(raw);
  if(!match)return "—";
  const whole=BigInt(match[2]).toLocaleString("en-GH");
  const fraction=(match[3]??"").padEnd(2,"0");
  const code=/^[A-Z]{3}$/.test(currency)?currency:null;
  if(!code)return "—";
  const sign=match[1]&&(BigInt(match[2])!==BigInt(0)||fraction!=="00")?"−":"";
  return sign+(code==="GHS"?"₵":code+" ")+whole+"."+fraction;
}
