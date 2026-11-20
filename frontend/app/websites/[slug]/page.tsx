import type { Metadata } from "next";
import { notFound } from "next/navigation";
import WebsiteCanvas, { type Branding } from "../../../components/WebsiteCanvas";

export const dynamic = "force-dynamic";

type PublicCompany = Pick<Branding, "short_name" | "display_name" | "logo_url" |
  "website_template" | "website_primary" | "website_secondary" | "website_hero_title" |
  "website_tagline" | "website_services" | "website_email" | "website_phone"> & {name:string;slug:string};

async function company(slug:string): Promise<PublicCompany|null> {
  if(!/^[a-z0-9-]{1,100}$/.test(slug)) return null;
  const upstream = process.env.ICOMMAND_API_UPSTREAM || process.env.CEDAR_API_UPSTREAM || "http://127.0.0.1:8184";
  try {
    const response = await fetch(`${upstream}/api/v1/public-websites/${slug}/`, {cache:"no-store"});
    if(!response.ok) return null;
    return await response.json() as PublicCompany;
  } catch { return null; }
}
export async function generateMetadata({params}:{params:Promise<{slug:string}>}):Promise<Metadata> {
  const {slug}=await params;
  const result=await company(slug);
  if(!result) return {title:"Website unavailable",robots:{index:false,follow:false}};
  return {
    title: `${result.name} | Security Services`,
    description:result.website_tagline||"Professional security services",
    robots:{index:false,follow:false}, // Keep staging sites unindexed until a verified domain is configured.
  };
}
export default async function PublishedWebsite({params}:{params:Promise<{slug:string}>}) {
  const {slug}=await params;
  const publicCompany=await company(slug);
  if(!publicCompany) notFound();
  const branding:Branding={
    ...publicCompany,
    organisation_id:0,
    organisation_name:publicCompany.name,
    display_name:publicCompany.name,
    portal_accent:publicCompany.website_secondary,
    portal_sidebar:publicCompany.website_primary,
    portal_highlight:"#EAC280",
    website_published:true,
    updated_at:"",
  };
  return <main className="website-public-page"><WebsiteCanvas branding={branding}/></main>;
}
