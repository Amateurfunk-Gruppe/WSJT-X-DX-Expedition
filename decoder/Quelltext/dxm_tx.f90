program dxm_tx
! Sendesignal fuer alle WSJT-X-Betriebsarten, wie WSJT-X es erzeugt
! (widgets/mainwindow.cpp: genStdMsgs/transmit, Modulator/Modulator.cpp).
! Aufruf:  dxm_tx MODE "NACHRICHT" f0_Hz ausgabe.f32 [TRperiode_s] [Submode 0-6]
!   MODE: FT8 FT4 FT2 FST4 FST4W Q65 JT65 JT9 JT4 WSPR MSK144
! Ausgabe: "SENT <msgsent>", "TONES n ...", Datei mit float32 bei 48 kHz (Amplitude 1)
  use packjt77
  interface
     subroutine gen65(msg00,ichk,msgsent0,itone,itype) bind(c)
       character*1 msg00(23), msgsent0(23)
       integer ichk, itone(126), itype
     end subroutine gen65
  end interface
  character*37 msg, msgsent, msg37
  character*22 msg22, sent22
  character*256 arg, fout
  character*8 mode
  integer itone(300), nsym, nsps, nwave, i3, n3, ichk, itype, nsub, iwspr, i, j
  character ft8bits(77), ft4bits(77)
  character*1 fstbits(101)
  character*1 m65(23), s65(23)
  real f0, fsample, bt, tr, dfreq, spacing, sps, phi, twopi
  real, allocatable :: wave(:)
  real*8 dphi8, phi8
  twopi = 8.0*atan(1.0)
  call get_command_argument(1, arg); mode = arg(1:8)
  call get_command_argument(2, arg); msg = arg(1:37)
  call get_command_argument(3, arg); read(arg,*) f0
  call get_command_argument(4, fout)
  tr = 15.0; nsub = 0
  if(command_argument_count().ge.5) then; call get_command_argument(5, arg); read(arg,*) tr; endif
  if(command_argument_count().ge.6) then; call get_command_argument(6, arg); read(arg,*) nsub; endif
  fsample = 48000.0
  ichk = 0; itype = 0; itone = 0
  msgsent = ' '

  select case (trim(mode))
  case ('FT8')
     i3 = 0; n3 = 0
     call genft8(msg, i3, n3, msgsent, ft8bits, itone)
     nsym = 79; nsps = 4*1920; bt = 2.0; nwave = nsym*nsps
     allocate(wave(nwave))
     call gen_ft8wave(itone, nsym, nsps, bt, fsample, f0, wave, wave, 0, nwave)
  case ('FT4')
     call genft4(msg, ichk, msgsent, ft4bits, itone)
     nsym = 103; nsps = 4*576; nwave = (nsym+2)*nsps
     allocate(wave(nwave))
     call gen_ft4wave(itone, nsym, nsps, fsample, f0, wave, wave, 0, nwave)
  case ('FT2')
     ! FT2 (WSJT-X Improved 3.1, kompatibel zu IU8LMC): Aufbau wie FT4, doppelt so schnell (NSPS 288)
     call genft4(msg, ichk, msgsent, ft4bits, itone)
     nsym = 103; nsps = 4*288; nwave = (nsym+2)*nsps
     allocate(wave(nwave))
     call gen_ft4wave(itone, nsym, nsps, fsample, f0, wave, wave, 0, nwave)
  case ('FST4', 'FST4W')
     iwspr = 0
     if(trim(mode).eq.'FST4W') iwspr = 1
     call genfst4(msg, ichk, msgsent, fstbits, itone, iwspr)
     nsps = 720
     if(nint(tr).eq.30) nsps = 1680
     if(nint(tr).eq.60) nsps = 3888
     if(nint(tr).eq.120) nsps = 8200
     if(nint(tr).eq.300) nsps = 21504
     if(nint(tr).eq.900) nsps = 66560
     if(nint(tr).eq.1800) nsps = 134400
     nsps = 4*nsps; nsym = 160; nwave = (nsym+2)*nsps
     dfreq = fsample/nsps
     allocate(wave(nwave))
     call gen_fst4wave(itone, nsym, nsps, nwave, fsample, 1, f0+1.5*dfreq, 0, wave, wave)
  case default
     ! Ton-Betriebsarten: Phasenstetige FSK wie im Modulator von WSJT-X
     select case (trim(mode))
     case ('Q65')
        i3 = -1; n3 = -1
        call genq65(msg, ichk, msgsent, itone, i3, n3)
        nsym = 85; sps = 1800
        if(nint(tr).eq.30) sps = 3600
        if(nint(tr).eq.60) sps = 7200
        if(nint(tr).eq.120) sps = 16000
        if(nint(tr).eq.300) sps = 41472
        spacing = (2.0**nsub)*12000.0/sps
     case ('JT65')
        msg22 = msg(1:22)
        do i=1,22; m65(i)=msg22(i:i); enddo; m65(23)=char(0)
        call gen65(m65, ichk, s65, itone, itype)
        sent22 = ' '
        do i=1,22
           if(s65(i).eq.char(0)) exit
           sent22(i:i)=s65(i)
        enddo
        msgsent = sent22
        nsym = 126; sps = 4096.0*12000.0/11025.0
        spacing = (2.0**min(nsub,2))*11025.0/4096.0
     case ('JT9')
        msg22 = msg(1:22)
        call gen9(msg22, ichk, sent22, itone, itype)
        msgsent = sent22
        nsym = 85; sps = 6912.0
        spacing = (2.0**nsub)*12000.0/6912.0
     case ('JT4')
        msg22 = msg(1:22)
        call gen4(msg22, ichk, sent22, itone, itype)
        msgsent = sent22
        nsym = 206; sps = 2520.0*12000.0/11025.0
        spacing = 4.375
        if(nsub.eq.1) spacing = 2*4.375
        if(nsub.eq.2) spacing = 4*4.375
        if(nsub.eq.3) spacing = 9*4.375
        if(nsub.eq.4) spacing = 18*4.375
        if(nsub.eq.5) spacing = 36*4.375
        if(nsub.eq.6) spacing = 72*4.375
     case ('WSPR')
        msg22 = msg(1:22)
        call genwspr(msg22, sent22, itone)
        msgsent = sent22
        nsym = 162; sps = 8192.0
        spacing = 12000.0/8192.0
     case ('MSK144')
        call genmsk_128_90(msg, ichk, msgsent, itone, itype)
        nsym = 144
        if(itone(41).lt.0) nsym = 40
        sps = 6.0; spacing = 1000.0; f0 = 1000.0
     case default
        write(*,'(a)') 'FEHLER unbekannte Betriebsart '//trim(mode)
        stop 1
     end select
     if(trim(mode).eq.'MSK144') then
        nwave = nint((tr - 0.5)*fsample)          ! schnelle Betriebsart: Rahmen wiederholen
     else
        nwave = nint(nsym*4.0*sps)
     endif
     allocate(wave(nwave))
     phi8 = 0.d0
     do j = 1, nwave
        i = int((j-1)/(4.0*sps))
        i = mod(i, nsym) + 1
        dphi8 = twopi*(f0 + itone(i)*spacing)/fsample
        phi8 = phi8 + dphi8
        if(phi8.gt.twopi) phi8 = phi8 - twopi
        wave(j) = sin(real(phi8))
     enddo
     ! Ausblenden am Ende (wie Modulator: letzte 0,017 Symbol)
     j = max(1, nwave - nint(0.017*4.0*sps))
     do i = j, nwave
        wave(i) = wave(i)*real(nwave-i)/real(max(1,nwave-j))
     enddo
  end select

  write(*,'(a,a)') 'SENT ', trim(msgsent)
  write(*,'(a,i4,300i4)') 'TONES ', nsym, (itone(i), i=1, min(nsym,300))
  write(*,'(a,i9)') 'SAMPLES ', nwave
  open(10, file=trim(fout), access='stream', form='unformatted', status='replace')
  write(10) wave
  close(10)
end program dxm_tx
