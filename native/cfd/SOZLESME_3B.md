# 3B ağ sözleşmesi: `hrma-mesh3d/1` (22 Ara 2026, ana model)

Ağ üreten kulvar ile çözücü kulvarı bu sözleşme üzerinden buluşur. İkisi de bu dosyayı OKUR, değiştirmez; eksik bulursa raporda "sözleşme önerisi" yazar.

## Eksenler
- `x` akış ekseni, `+x` lüle çıkışına doğru. `y`, `z` enine. `r = √(y²+z²)`, `θ = atan2(z, y)`.
- Uzunluk metre, açı radyan (yalnız `rotation_deg` derece). Hepsi float64, C-bitişik.
- Blok yerel yönleri `(i, j, k)` sağ elli: hücre hacmi pozitif. Lüle bloklarında `i` akış, `j` eksenden duvara, `k` artan `θ`.

## Python nesnesi (dict; diske `npz` + `json`)
```
{'schema': 'hrma-mesh3d/1', 'length_unit': 'm',
 'blocks': [{'name': str, 'nodes': ndarray (ni+1, nj+1, nk+1, 3)}, ...],
 'interfaces': [{'a': {'block': int, 'face': F, 'range': R},
                 'b': {'block': int, 'face': F, 'range': R},
                 'transform': [t1, t2, t3], 'rotation_deg': 0.0}, ...],
 'patches': [{'name': str, 'kind': K, 'block': int, 'face': F, 'range': R, 'params': {}}, ...],
 'meta': {...}}
```
- `F` ∈ `i- i+ j- j+ k- k+`.
- `R = [[lo, hi], [lo, hi]]`: yüz düzlemindeki iki yönün HÜCRE dizini, yarı açık. Yön sırası artan harf: `i` yüzünde (j, k), `j` yüzünde (i, k), `k` yüzünde (i, j).
- `transform`: CGNS 1-1 anlamı. `transform[d] = ±m`: a bloğunun `d+1`'inci yönü b bloğunun `m`'inci yönüne (işaret −ise ters) karşılık gelir.
- `rotation_deg`: periyodik yüzde a'yı `x` çevresinde bu kadar döndürünce b'ye oturur; hız vektörü de aynı dönüşle taşınır. Sıradan arayüzde 0.
- `K` ∈ `inlet_total` (`p0`, `T0`), `outlet_pressure` (`p`), `farfield` (`p`, `T`, `u`), `slip_wall`, `noslip_adiabatic`, `noslip_isothermal` (`T_wall`), `symmetry`.

## Değişmezler (üreten denetler, çözen yeniden denetler; tutmazsa adlı ret)
1. Her sınır yüz hücresi TAM BİR arayüze ya da yamaya aittir.
2. Arayüzde düğümler çakışır: `≤ 1e-12 · L`.
3. Her hücrenin hacmi pozitif; yüz vektörleri kapalı (`|Σ S| ≤ 1e-14 · S_ref`).
4. Yüz vektörü yalnız o yüzün dört düğümünden, iki komşu hücre için aynı formülle hesaplanır.

## Durum
Korunumlu değişkenler `U (5, ni, nj, nk)`: ρ, ρu, ρv, ρw, ρE. Yüz vektörleri `+i`, `+j`, `+k` yönlü. 2B eksenel simetrik çekirdekle kıyasta tam çevre alınır (2π çarpanı ağın kendisindedir).
