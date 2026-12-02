module dxm_out
  use ft8_decode
  use dxm_flags
  implicit none
  logical :: ltry_a8 = .false.        ! wie WSJT-X (decoder.f90): a8 nur, solange nichts auf der Rx-Frequenz kam
  integer :: nfqso_out = 1500
  integer, parameter :: MAXOUT=400
  character(len=40) :: printed(MAXOUT)
  integer :: nprinted = 0
contains
  subroutine dxm_callback(this,sync,snr,dt,freq,decoded,nap,qual)
    class(ft8_decoder), intent(inout) :: this
    real, intent(in) :: sync
    integer, intent(in) :: snr
    real, intent(in) :: dt
    real, intent(in) :: freq
    character(len=37), intent(in) :: decoded
    integer, intent(in) :: nap
    real, intent(in) :: qual
    character(len=40) :: key
    integer :: j
    if(.false.) print*, sync, snr
    if(abs(freq-nfqso_out).lt.3.0) ltry_a8=.false.
    write(key,'(i1,a1,a37)') dxm_kind, ':', decoded
    do j=1,nprinted
       if(printed(j).eq.key) return
    enddo
    if(nprinted.lt.MAXOUT) then
       nprinted=nprinted+1
       printed(nprinted)=key
    endif
    write(*,1000) dxm_kind, dxm_snr, dt, nint(freq), dxm_nsync, nap, qual, trim(decoded)
1000 format(i1,'|',f6.1,'|',f5.2,'|',i5,'|',i3,'|',i2,'|',f5.2,'|',a)
    flush(6)
  end subroutine dxm_callback
end module dxm_out

program dxm_ft8
! DX-Monitor FT8-Decoder
! Der Decoder ist der aus WSJT-X (lib/ft8_decode.f90, lib/ft8/ft8b.f90). Einzige Aenderung:
! Decodes, die WSJT-X als "wahrscheinlich falsch" wegwirft, werden markiert und ausgegeben.
!
! Aufruf:  dxm_ft8 datei.wav [RxHz] [Rufzeichen] [Tiefe] [FminHz] [FmaxHz] [AP 0/1] [DXCall] [QSO 0-5] [TxHz]
!                   [DXGrid] [A7Datei]
!   AP      = WSJT-X Menue Decode -> Enable AP (FT8). Ohne Angabe: an (wie frueher). WSJT-X: aus.
!   DXCall  = Rufzeichen der Gegenstation ('-' = keine), fuer AP-Typen 3-6 wie in WSJT-X
!   QSO     = Stand des QSOs wie m_QSOProgress in WSJT-X (0 CQ, 1 Tx1 ... 5 Tx5)
!   TxHz    = eigene Sendefrequenz (AP-Typen 3-6 gelten nur um Rx- und Tx-Frequenz)
!   DXGrid  = Locator der Gegenstation ('-' = keiner), fuer a8 wie in WSJT-X
!   A7Datei = Datei, in der die Decodes der vorigen Perioden stehen (a7 wie in WSJT-X, das als
!             Dauerprogramm laeuft; dieser Decoder startet je Periode neu). '-' = ohne a7
! Ausgabe je Decode eine Zeile:  Art|SNR|DT|Hz|nsync|AP|Qualitaet|Nachricht
!   Art 0 = normaler Decode, 1 = False Decode (Sync/SNR), 2 = False Decode (Sonderformat)
  use ft8_decode
  use dxm_flags
  use ft8_a7
  use dxm_out
  implicit none
  integer, parameter :: NPTS=15*12000
  integer*2 iwave(NPTS), id2a(NPTS)
  type(ft8_decoder) :: dec
  character(len=512) :: fname, arg, a7datei
  character(len=12) :: mycall12, hiscall12
  character(len=6) :: hisgrid
  integer :: nfqso, ndepth, nfa, nfb, nutc, nargs, ios, i, k, nzh(3)
  integer :: nsamp, nrate, nchan, nbits, nlen, nread
  character(len=4) :: ckid
  integer(kind=4) :: csize, riffsize
  integer(kind=2) :: fmt_tag, chans, bits, balign
  integer(kind=4) :: srate, brate
  logical :: newdat, found, lapon, ex
  integer :: magic
  integer :: iap, nqso, nftx
  logical(kind=1) :: ldiskdat

  nargs = command_argument_count()
  if(nargs.lt.1) then
     write(*,'(a)') 'Aufruf: dxm_ft8 datei.wav [RxHz] [Rufzeichen] [Tiefe 1-3] [FminHz] [FmaxHz] [AP 0/1] [DXCall] [QSO 0-5] [TxHz]'
     stop 1
  endif
  call get_command_argument(1, fname)
  nfqso=1500; mycall12=' '; ndepth=3; nfa=200; nfb=4000
  if(nargs.ge.2) then; call get_command_argument(2,arg); read(arg,*,iostat=ios) nfqso; endif
  if(nargs.ge.3) then; call get_command_argument(3,arg); mycall12=arg(1:12); endif
  if(nargs.ge.4) then; call get_command_argument(4,arg); read(arg,*,iostat=ios) ndepth; endif
  if(nargs.ge.5) then; call get_command_argument(5,arg); read(arg,*,iostat=ios) nfa; endif
  if(nargs.ge.6) then; call get_command_argument(6,arg); read(arg,*,iostat=ios) nfb; endif
  iap=1
  if(nargs.ge.7) then; call get_command_argument(7,arg); read(arg,*,iostat=ios) iap; endif
  lapon=(iap.ne.0)
  hiscall12=' '
  if(nargs.ge.8) then; call get_command_argument(8,arg); hiscall12=arg(1:12); endif
  if(hiscall12.eq.'-') hiscall12=' '
  nqso=0
  if(nargs.ge.9) then; call get_command_argument(9,arg); read(arg,*,iostat=ios) nqso; endif
  nqso=max(0,min(5,nqso))
  nftx=nfqso
  if(nargs.ge.10) then; call get_command_argument(10,arg); read(arg,*,iostat=ios) nftx; endif
  hisgrid=' '
  if(nargs.ge.11) then; call get_command_argument(11,arg); hisgrid=arg(1:6); endif
  if(hisgrid(1:1).eq.'-') hisgrid=' '
  a7datei='-'
  if(nargs.ge.12) call get_command_argument(12,a7datei)
  nfqso_out=nfqso
  if(mycall12.eq.'-') mycall12=' '
  ndepth=max(1,min(3,ndepth))

! ---------- WAV lesen (RIFF, 16 Bit PCM, mono, 12000 Hz wie von WSJT-X gespeichert)
  open(10, file=trim(fname), status='old', access='stream', form='unformatted', iostat=ios)
  if(ios.ne.0) then
     write(*,'(a)') 'FEHLER|Datei nicht lesbar: '//trim(fname)
     stop 2
  endif
  read(10,iostat=ios) ckid, riffsize
  if(ios.ne.0 .or. ckid.ne.'RIFF') then
     write(*,'(a)') 'FEHLER|keine WAV-Datei'
     stop 2
  endif
  read(10) ckid
  nrate=0; nchan=0; nbits=0; found=.false.
  do
     read(10,iostat=ios) ckid, csize
     if(ios.ne.0) exit
     if(ckid.eq.'fmt ') then
        read(10) fmt_tag, chans, srate, brate, balign, bits
        nrate=srate; nchan=chans; nbits=bits
        if(csize.gt.16) call skip(10, csize-16)
     else if(ckid.eq.'data') then
        found=.true.
        exit
     else
        call skip(10, csize)
     endif
  enddo
  if(.not.found .or. nbits.ne.16 .or. nchan.ne.1 .or. nrate.ne.12000) then
     write(*,'(a,3i7)') 'FEHLER|WAV-Format nicht unterstuetzt (Rate/Kanaele/Bits):', nrate, nchan, nbits
     stop 2
  endif
  nsamp=min(NPTS, csize/2)
  iwave=0
  read(10,iostat=ios) iwave(1:nsamp)
  close(10)

! ---------- UTC aus dem Dateinamen (yymmdd_hhmmss.wav)
  nutc=0
  k=index(fname,'.wav',back=.true.)
  if(k.eq.0) k=index(fname,'.WAV',back=.true.)
  if(k.gt.6) read(fname(k-6:k-1),*,iostat=ios) nutc
  if(ios.ne.0) nutc=0

! ---------- Wie jt9 beim Lesen von Dateien: Fruehdecodierung bei 41 und 47 Symbolen, dann voll (50)
  ltry_a8=.true.; ldiskdat=.true.
  nprinted=0
! ---------- a7: Decodes der vorigen Perioden laden (wie im Dauerbetrieb von WSJT-X)
  if(a7datei(1:1).ne.'-') then
     inquire(file=trim(a7datei), exist=ex)
     if(ex) then
        open(11, file=trim(a7datei), access='stream', form='unformatted', status='old', iostat=ios)
        if(ios.eq.0) then
           read(11,iostat=ios) magic
           if(ios.eq.0 .and. magic.eq.7700+MAXDEC) read(11,iostat=ios) ndec, dt0, f0, msg0
           if(ios.eq.0 .and. magic.eq.7700+MAXDEC) then
              dxm_a7_geladen=.true.
           else
              ndec=0; dt0=0.; f0=0.; msg0=' '
           endif
           close(11)
        endif
     endif
  endif
  nzh=(/41,47,50/)
  do i=1,3
     nlen=nzh(i)*3456
     id2a=0
     id2a(1:min(nlen,NPTS))=iwave(1:min(nlen,NPTS))
     newdat=.true.
     call dec%decode(dxm_callback,id2a,nqso,nfqso,nftx,newdat,nutc,nfa,nfb,  &
          nzh(i),ndepth,0.0,0,.false.,lapon,ltry_a8,.false.,50,          &
          mycall12,hiscall12,hisgrid,ldiskdat)
  enddo
! ---------- a7: Decodes dieser Periode fuer die naechste merken
  if(a7datei(1:1).ne.'-') then
     open(11, file=trim(a7datei), access='stream', form='unformatted', status='replace', iostat=ios)
     if(ios.eq.0) then
        write(11) 7700+MAXDEC, ndec, dt0, f0, msg0
        close(11)
     endif
  endif
  write(*,'(a)') 'ENDE'

contains

  subroutine skip(lun, n)
    integer, intent(in) :: lun, n
    character(len=1) :: c
    integer :: j
    do j=1,n
       read(lun) c
    enddo
  end subroutine skip



end program dxm_ft8
