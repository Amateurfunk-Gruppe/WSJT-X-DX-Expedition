module dxm_flags
! DX-Monitor: Merker fuer Decodes, die WSJT-X als "wahrscheinlich falsch" verwerfen wuerde.
!   dxm_kind = 0  normaler Decode (so wie in WSJT-X)
!   dxm_kind = 1  False Decode: zu wenig Sync (nsync<=10) und SNR unter -25 dB
!   dxm_kind = 2  False Decode: Contest-/Sonderformat (/R, "TU;", ...) ausserhalb eines Contests
  integer :: dxm_kind = 0
  integer :: dxm_nsync = 0
  real    :: dxm_snr = 0.0
! a7-Daten (Decodes der vorigen Perioden) aus einer Datei geladen: nicht beim ersten Aufruf loeschen
  logical :: dxm_a7_geladen = .false.
end module dxm_flags
