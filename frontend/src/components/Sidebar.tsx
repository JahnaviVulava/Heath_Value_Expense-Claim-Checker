import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { BarChart3, CircleUserRound, ClipboardList, Info, LogOut, Menu, PlusCircle, Trash2, Upload, X } from 'lucide-react'
import type { NavigationPage, Page } from '../types'
import { navigationItems } from '../navigation'
import { Brand } from './Brand'
import { loadProfilePhoto, removeProfilePhoto, saveProfilePhoto } from '../storage/profilePhoto.mjs'
import { validateProfileImage } from '../receipts/fileValidation.mjs'
import { hasRecognizedRole } from '../auth/roles.mjs'

const navIcons = { dashboard: BarChart3, submit: PlusCircle, history: ClipboardList, about: Info }
export function Sidebar({ page, onNavigate, health, roles, email, onLogout }: { page: Page; onNavigate: (page: NavigationPage) => void; health:'checking'|'online'|'offline'; roles: string[]; email: string; onLogout: () => void }) {
  const [mobileOpen,setMobileOpen]=useState(false),[photo,setPhoto]=useState(''),[profileOpen,setProfileOpen]=useState(false),[photoError,setPhotoError]=useState('')
  const input=useRef<HTMLInputElement>(null)
  useEffect(()=>{let active=true;let current='';void loadProfilePhoto().then(blob=>{if(blob&&active){current=URL.createObjectURL(blob);setPhoto(current)}}).catch(()=>{if(active)setPhotoError('Local profile storage is unavailable.')});return()=>{active=false;if(current)URL.revokeObjectURL(current)}},[])
  const navigate=(next:NavigationPage)=>{onNavigate(next);setMobileOpen(false)}
  const handlePhoto=async(e:ChangeEvent<HTMLInputElement>)=>{const inputElement=e.currentTarget;const file=inputElement.files?.[0];if(!file)return;const check=validateProfileImage(file);if(!check.valid){setPhotoError(check.error||'The selected photo is not supported.');inputElement.value='';return}try{await saveProfilePhoto(file);const next=URL.createObjectURL(file);if(photo)URL.revokeObjectURL(photo);setPhoto(next);setPhotoError('');setProfileOpen(false)}catch{setPhotoError('Could not save the profile photo in this browser.')}inputElement.value=''}
  const removePhoto=async()=>{try{await removeProfilePhoto();if(photo)URL.revokeObjectURL(photo);setPhoto('');setPhotoError('');setProfileOpen(false)}catch{setPhotoError('Could not remove the profile photo.')}}
  const indicator=health==='online'?'bg-emerald-400':health==='offline'?'bg-rose-400':'bg-slate-400'
  const visibleNavigation = hasRecognizedRole(roles) ? navigationItems.filter(({ id }) => id === 'dashboard' || id === 'about' || (roles.includes('EMPLOYEE') && (id === 'submit' || id === 'history'))) : []
  return <>
    <button type="button" className="fixed left-4 top-4 z-40 grid h-11 w-11 place-items-center rounded-xl bg-navy-950 text-white shadow-lg md:hidden" onClick={()=>setMobileOpen(true)} aria-label="Open navigation" aria-expanded={mobileOpen} aria-controls="primary-navigation"><Menu size={21}/></button>
    {mobileOpen&&<button className="fixed inset-0 z-40 bg-navy-950/40 md:hidden" onClick={()=>setMobileOpen(false)} aria-label="Close navigation overlay"/>}
    <aside id="primary-navigation" className={`fixed inset-y-0 left-0 z-50 flex w-[264px] flex-col bg-navy-950 px-4 py-6 text-white transition-transform md:sticky md:top-0 md:z-20 md:h-screen md:visible md:translate-x-0 ${mobileOpen?'visible translate-x-0':'invisible -translate-x-full'}`}>
      <div className="flex items-center justify-between px-2"><Brand/><button className="grid h-9 w-9 place-items-center rounded-lg text-slate-300 hover:bg-white/10 md:hidden" onClick={()=>setMobileOpen(false)} aria-label="Close navigation"><X size={19}/></button></div>
      <nav className="mt-10 space-y-1" aria-label="Main navigation">{visibleNavigation.map(({id,label})=>{const Icon=navIcons[id];return <button key={id} type="button" onClick={()=>navigate(id)} aria-current={page===id?'page':undefined} className={`flex w-full items-center gap-3 rounded-xl px-3 py-3 text-left text-sm font-medium ${page===id?'bg-brand-600 text-white shadow-md':'text-slate-300 hover:bg-white/10 hover:text-white'}`}><Icon size={19} aria-hidden="true"/>{label}</button>})}</nav>
      <div className="mt-auto">
        <div className="relative rounded-2xl border border-white/10 bg-white/[0.06] p-3"><div className="flex items-center gap-3"><button type="button" onClick={()=>setProfileOpen(!profileOpen)} aria-expanded={profileOpen} aria-label="Profile photo options" className="grid h-11 w-11 shrink-0 place-items-center overflow-hidden rounded-full border border-white/20 bg-white/10 text-slate-200 focus:outline-none focus:ring-2 focus:ring-brand-300">{photo?<img src={photo} alt="Local profile" className="h-full w-full object-cover"/>:<CircleUserRound size={27}/>}</button><div className="min-w-0"><p className="truncate text-sm font-semibold" title={email}>{email}</p><p className="text-xs text-slate-400">{roles.join(' · ')}</p></div></div>
          {profileOpen&&<div className="mt-3 grid gap-2"><input ref={input} type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" className="sr-only" aria-label="Choose profile photo" onChange={handlePhoto}/><button type="button" className="flex items-center gap-2 rounded-lg bg-white/10 px-3 py-2 text-sm hover:bg-white/15" onClick={()=>input.current?.click()}><Upload size={15}/>{photo?'Change photo':'Upload photo'}</button>{photo&&<button type="button" className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-rose-200 hover:bg-white/10" onClick={()=>void removePhoto()}><Trash2 size={15}/>Remove photo</button>}<p className="text-[11px] text-slate-400">JPG, JPEG or PNG · up to 2 MB</p></div>}
          {photoError&&<p role="alert" className="mt-2 text-xs text-rose-200">{photoError}</p>}
        </div>
        <button type="button" onClick={onLogout} className="mt-3 flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-slate-300 hover:bg-white/10 hover:text-white"><LogOut size={16}/>Sign out</button>
        <div className="mt-3 rounded-2xl border border-white/10 bg-white/[0.06] p-3"><p className="flex items-center gap-2 text-sm font-semibold"><span className={`h-2.5 w-2.5 rounded-full ${indicator}`}/>{health==='online'?'API reachable':health==='offline'?'API unavailable':'Checking API'}</p><p className="mt-1 text-[11px] leading-relaxed text-slate-400">Connection indicator only; database health is not verified.</p></div>
        <p className="mt-4 px-2 text-[11px] text-slate-500">Rules-based benchmark interface</p>
      </div>
    </aside>
  </>
}
