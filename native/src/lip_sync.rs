use rustfft::{num_complex::Complex, Fft, FftPlanner};
use std::f64::consts::TAU;
use std::sync::{Arc, OnceLock};

const FFT_SIZE: usize = 2048;
const VOWELS: usize = 5;
const BANDS: [f64; 6] = [200., 500., 900., 1400., 2200., 3200.];
static SPECTRUM: OnceLock<Arc<dyn Fft<f64>>> = OnceLock::new();

fn window(frame_len: usize) -> Vec<f64> {
    let width = frame_len.saturating_sub(1).max(1) as f64;
    (0..frame_len.min(FFT_SIZE)).map(|i| 0.5 - 0.5 * (TAU * i as f64 / width).cos()).collect()
}

/// One overlapping PCM window per mouth cue. Reuse the spectrum and scratch
/// buffers for all frames of a clip, including the shortened edge windows.
pub fn acoustic(samples: &[f32], rate: u32, step: usize, output: &mut [[f64; VOWELS]]) {
    let spacing = 1. / (FFT_SIZE as f64 * (1. / f64::from(rate)));
    let first_bin = |limit: f64| (0..=FFT_SIZE / 2).find(|&i| i as f64 * spacing >= limit).unwrap_or(FFT_SIZE / 2 + 1);
    let boundaries = BANDS.map(first_bin);
    let hiss_start = (0..=FFT_SIZE / 2).find(|&i| i as f64 * spacing > 4000.).unwrap_or(FFT_SIZE / 2 + 1);
    let mut spectrum = None;
    let mut windows: Vec<(usize, Vec<f64>)> = Vec::with_capacity(3);

    for (frame_index, row) in output.iter_mut().enumerate() {
        *row = [0.; VOWELS];
        let center = frame_index * step;
        let frame = &samples[center.saturating_sub(step)..(center + step).min(samples.len())];
        if frame.len() <= 16 { continue; }
        let power: f64 = frame.iter().map(|&x| f64::from(x * x)).sum();
        let opening = ((power / frame.len() as f64).sqrt() - 0.006).mul_add(7., 0.).clamp(0., 0.9);
        if opening <= 0.01 { continue; }

        let (fft, buffer, scratch) = spectrum.get_or_insert_with(|| {
            let fft = SPECTRUM.get_or_init(|| FftPlanner::new().plan_fft_forward(FFT_SIZE));
            let zero = Complex::new(0., 0.);
            (fft, vec![zero; FFT_SIZE], vec![zero; fft.get_inplace_scratch_len()])
        });
        let window_index = windows.iter().position(|(len, _)| *len == frame.len()).unwrap_or_else(|| {
            windows.push((frame.len(), window(frame.len())));
            windows.len() - 1
        });
        buffer.fill(Complex::new(0., 0.));
        for ((target, &sample), &weight) in buffer.iter_mut().zip(frame).zip(&windows[window_index].1) {
            target.re = f64::from(sample) * weight;
        }
        fft.process_with_scratch(buffer, scratch);

        let sum = |from: usize, to: usize| -> f64 {
            buffer[from..to].iter().map(Complex::norm_sqr).sum()
        };
        let mut bands = [0.; VOWELS];
        for (i, band) in bands.iter_mut().enumerate() {
            *band = sum(boundaries[i], boundaries[i + 1]);
        }
        let total = bands.iter().sum::<f64>().max(1e-12);
        let [low, mid, vowel, bright, high] = bands.map(|power| power / total);
        let weights = [mid + 0.4 * vowel, high, low * (1. - bright - high), bright, vowel * 0.7].map(|v| v * v);
        let hiss = sum(hiss_start, FFT_SIZE / 2 + 1) / sum(0, FFT_SIZE / 2 + 1).max(1e-12);
        let scale = opening * (1. - hiss * 2.).max(0.2) / weights.iter().sum::<f64>().max(1e-12);
        *row = weights.map(|weight| weight * scale);
    }
}
