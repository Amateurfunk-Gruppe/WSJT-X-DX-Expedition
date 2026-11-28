program dxm_ft8tx
! FT8-Sendesignal wie WSJT-X (mainwindow.cpp, m_mode=="FT8"):
!   genft8(message,i3,n3,msgsent,ft8msgbits,itone)
!   gen_ft8wave(itone,nsym=79,nsps=4*1920,bt=2.0,fsample=48000,f0,wave,icmplx=0,nwave)
! Aufruf: dxm_ft8tx "NACHRICHT" f0_Hz ausgabe.f32
! Ausgabe: Zeile "SENT <msgsent>", Zeile "TONES <79 Töne>", Datei mit float32-Abtastwerten (48 kHz)
  use packjt77
  character*37 msg, msgsent
  character*256 arg, fout
  integer itone(79), i3, n3, nsym, nsps, icmplx, nwave
  character ft8msgbits(77)
  real bt, fsample, f0
  real, allocatable :: wave(:)
  call get_command_argument(1, arg); msg = arg(1:37)
  call get_command_argument(2, arg); read(arg,*) f0
  call get_command_argument(3, fout)
  i3 = 0; n3 = 0
  call genft8(msg, i3, n3, msgsent, ft8msgbits, itone)
  nsym = 79; nsps = 4*1920; fsample = 48000.0; bt = 2.0; icmplx = 0
  nwave = nsym*nsps
  allocate(wave(nwave))
  call gen_ft8wave(itone, nsym, nsps, bt, fsample, f0, wave, wave, icmplx, nwave)
  write(*,'(a,a)') 'SENT ', trim(msgsent)
  write(*,'(a,79i1)') 'TONES ', itone
  open(10, file=trim(fout), access='stream', form='unformatted', status='replace')
  write(10) wave
  close(10)
end program dxm_ft8tx
