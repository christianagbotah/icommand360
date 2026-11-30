"use client";
import type { CSSProperties } from "react";
import { ArrowRight, ArrowUpRight, CheckCircle2, ChevronRight, Eye, LockKeyhole, RadioTower, Shield, ShieldCheck, Users, Video } from "lucide-react";

export type WebsiteTemplate = "corporate" | "command" | "modern" | "executive";
export type Branding = {
  organisation_id: number;
  organisation_name: string;
  display_name: string;
  short_name: string;
  logo_url: string;
  portal_accent: string;
  portal_sidebar: string;
  portal_highlight: string;
  website_template: WebsiteTemplate;
  website_primary: string;
  website_secondary: string;
  website_hero_title: string;
  website_tagline: string;
  website_services: {title:string;description:string}[];
  website_email: string;
  website_phone: string;
  website_published: boolean;
  updated_at: string|null;
};

export const siteTemplates: {id:WebsiteTemplate; title:string; subtitle:string}[] = [
  {id:"corporate",title:"Corporate Classic",subtitle:"Traditional, credible and service-led"},
  {id:"command",title:"Command Dark",subtitle:"Strong visual identity for security"},
  {id:"modern",title:"Modern Clean",subtitle:"Minimal, clear and contemporary"},
  {id:"executive",title:"Executive Premium",subtitle:"Elegant, premium presentation"},
];

const color=(s:string,fallback:string) => /^#[0-9a-fA-F]{6}$/.test(s)?s:fallback;

function BrandMark({name,logo_url}:{name:string;logo_url:string}) {
  return logo_url.startsWith("https://")
    ? <img className="web-logo" src={logo_url} alt={name+" logo"} referrerPolicy="no-referrer"/>
    : <span className="web-brand-icon"><ShieldCheck size={22}/></span>;
}

export default function WebsiteCanvas({branding,compact=false}:{branding:Branding;compact?:boolean}) {
  const company=branding.display_name||branding.organisation_name||"Your Security Company";
  const headline=branding.website_hero_title||"Protection built around what matters.";
  const subtitle=branding.website_tagline||"Professional security services, trusted teams and dependable solutions.";
  const name=branding.short_name||company;
  const template=branding.website_template;
  const style={
    "--web-primary":color(branding.website_primary,"#102A43"),
    "--web-secondary":color(branding.website_secondary,"#0E827D"),
  } as CSSProperties;
  const services = (branding.website_services||[]).map((service,index)=>({
    ...service,icon:[Shield,Video,Users][index%3]
  }));
  const renderServices=(eyebrow:string,title:string)=>services.length?
    <section className="web-services" id="services"><div className="web-section-heading"><span>{eyebrow}</span><h3>{title}</h3></div>{cards}</section>:
    compact?<section className="web-services web-empty-services"><div className="web-section-heading"><span>SERVICES</span><h3>Your services will appear here.</h3></div><p>Add company services in the website studio to personalize this section.</p></section>:null;
  const header=<header className="web-topbar">
    <div className="web-identity"><BrandMark name={company} logo_url={branding.logo_url}/><strong>{name}</strong></div>
    <div className="web-menu"><a href="#about">About</a>{services.length>0&&<a href="#services">Services</a>}<a href="#contact">Contact</a></div>
    <a href="#contact" className="web-contact-label">Get in touch <ArrowUpRight size={15}/></a>
  </header>;
  const cards=<div className="web-cards">{services.map(({icon:Icon,title,description})=><article key={title} className="web-service-card">
    <div className="web-service-icon"><Icon size={compact?18:24}/></div><strong>{title}</strong><p>{description}</p><a className="web-service-link" href="#contact">Contact us <ArrowRight size={13}/></a></article>)}</div>;
  return <div className={`web-canvas web-template-${template} ${compact?"web-compact":""}`} style={style}>
    {header}
    {template==="corporate" && <>
      <div id="about" className="web-hero web-corporate-hero">
        <div className="web-copy"><div className="web-eyebrow"><span/> SECURITY YOU CAN RELY ON</div><h2>{headline}</h2><p>{subtitle}</p><div className="web-hero-actions"><a href={services.length?"#services":"#contact"} className="web-button">Our services <ArrowRight size={16}/></a><a href="#contact" className="web-text-cta">Get in touch <ChevronRight size={15}/></a></div></div>
        <div className="web-illustration"><div className="web-circle-ring"><Shield size={compact?55:100} strokeWidth={1.1}/></div><span className="web-icon-corner"><CheckCircle2 size={20}/></span><span className="web-illustration-label">SECURITY EXCELLENCE</span></div>
      </div>{renderServices("OUR EXPERTISE","Comprehensive protection solutions")}
    </>}
    {template==="command" && <>
      <div id="about" className="web-hero web-command-hero"><div className="web-command-lines"><RadioTower size={compact?34:60}/><span>OPERATIONS • PROTECTION • TRUST</span></div>
        <div className="web-eyebrow">SECURITY WITHOUT COMPROMISE</div><h2>{headline}</h2><p>{subtitle}</p>
        <a href={services.length?"#services":"#contact"} className="web-button">Explore our solutions <ArrowUpRight size={16}/></a><div className="web-command-art"><Shield size={compact?125:240} strokeWidth={.7}/></div>
      </div>{renderServices("WHAT WE DO","Security that moves with you.")}
    </>}
    {template==="modern" && <>
      <div id="about" className="web-hero web-modern-hero"><div className="web-modern-top"><div className="web-eyebrow">PROFESSIONAL PROTECTION</div><span className="web-modern-mark">●</span></div>
        <h2>{headline}</h2><div className="web-modern-bottom"><p>{subtitle}</p><a href={services.length?"#services":"#contact"} className="web-button">Discover services <ArrowUpRight size={16}/></a></div>
      </div>{renderServices("CAPABILITIES","Thoughtful security. Built for people.")}
    </>}
    {template==="executive" && <>
      <div id="about" className="web-hero web-executive-hero"><div className="web-hero-left"><div className="web-eyebrow">EXCELLENCE IN SECURITY SERVICES</div><div className="web-pretitle">TRUST. DISCIPLINE. INTEGRITY.</div>
        <h2>{headline}</h2><p>{subtitle}</p><a href={services.length?"#services":"#contact"} className="web-button">View services <ArrowRight size={16}/></a></div>
        <div className="web-hero-right"><div className="web-exec-emblem"><ShieldCheck size={compact?70:130} strokeWidth={.8}/><span>ESTABLISHED EXPERTISE</span></div></div>
      </div>{renderServices("OUR SERVICES","Confidence in every detail.")}
    </>}
    <footer className="web-footer" id="contact"><div className="web-footer-left"><strong>{company}</strong>
      {branding.website_email&&<a href={`mailto:${branding.website_email}`}>{branding.website_email}</a>}
      {branding.website_phone&&<a href={`tel:${branding.website_phone.replace(/[^0-9+]/g,"")}`}>{branding.website_phone}</a>}
    </div><span>© {new Date().getFullYear()} {company}</span></footer>
  </div>;
}
