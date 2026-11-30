// Parse the exact offline-signer envelope. The server remains authoritative.
export type SignedResponse = {challenge:string;domain:"icommand360.post-proof.response.v1";signature:string};
const DOMAIN="icommand360.post-proof.response.v1";
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const SIGNATURE=/^[A-Za-z0-9_-]{85}[AQgw]$/;
export function parseSignedResponse(raw:string):SignedResponse{
 if(typeof raw!=="string"||raw.length>512)throw new Error("Invalid signed response size.");
 const text=raw.trim();
 let data:unknown;
 try{data=JSON.parse(text);}catch{throw new Error("Invalid signed response JSON.");}
 if(!data||typeof data!=="object"||Array.isArray(data))throw new Error("Invalid signed response.");
 const value=data as Record<string,unknown>;
 const {challenge,domain,signature}=value;
 if(typeof challenge!=="string"||!UUID.test(challenge)||domain!==DOMAIN||typeof signature!=="string"||!SIGNATURE.test(signature))throw new Error("Invalid signed response fields.");
 const result:SignedResponse={challenge,domain,signature};
 if(JSON.stringify(result)!==text)throw new Error("Signed response is not canonical.");
 return result;
}
