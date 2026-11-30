/** Advisory one-time local preview. Not a measurement of verified presence. */
export type Fence={latitude:number;longitude:number;radius_m:number;max_accuracy_m:number};
export type Position={latitude:number;longitude:number;accuracy:number;timestamp:number};
export type Assessment="inside_estimate"|"outside_estimate"|"uncertain";
const finite=(n:number)=>Number.isFinite(n);
function validCoordinates(latitude:number,longitude:number){
 return finite(latitude)&&finite(longitude)&&Math.abs(latitude)<=90&&Math.abs(longitude)<=180;
}
export function distanceMetres(a:{latitude:number;longitude:number},b:{latitude:number;longitude:number}){
 if(!validCoordinates(a.latitude,a.longitude)||!validCoordinates(b.latitude,b.longitude))return NaN;
 const rad=Math.PI/180;
 const dlat=(b.latitude-a.latitude)*rad,dlon=(b.longitude-a.longitude)*rad;
 const h=Math.sin(dlat/2)**2+Math.cos(a.latitude*rad)*Math.cos(b.latitude*rad)*Math.sin(dlon/2)**2;
 return 2*6371008.8*Math.asin(Math.sqrt(Math.min(1,Math.max(0,h))));
}
export function assessFence(fence:Fence,position:Position,now:number):Assessment{
 if(!validCoordinates(fence.latitude,fence.longitude)||!validCoordinates(position.latitude,position.longitude)
   ||!Number.isInteger(fence.radius_m)||fence.radius_m<25||fence.radius_m>5000
   ||!Number.isInteger(fence.max_accuracy_m)||fence.max_accuracy_m<1||fence.max_accuracy_m>Math.min(1000,fence.radius_m)
   ||!finite(position.accuracy)||position.accuracy<1||position.accuracy>fence.max_accuracy_m
   ||!finite(now)||!finite(position.timestamp)||position.timestamp>now+1000||now-position.timestamp>30000)return "uncertain";
 const distance=distanceMetres(fence,position);
 // The browser's accuracy is an estimate, not a guaranteed error bound.
 if(distance+position.accuracy<=fence.radius_m)return "inside_estimate";
 if(distance-position.accuracy>fence.radius_m)return "outside_estimate";
 return "uncertain";
}
