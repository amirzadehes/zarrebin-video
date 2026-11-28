"""Audio quality check of a FINISHED video (reports only: never changes a file, never fails the build).
usage: python tools/audio_qa.py <video.mp4> [episode]
  episode (optional) -> also compares the music level with the voice level using episodes/<ep>/voice.mp3 + music.wav
writes audio_qa.json next to the video (or episodes/<ep>/audio_qa.json) and prints the findings (Persian) for build.log.

Rules:
  loudness    integrated loudness should be near -14 LUFS (YouTube / Instagram target); warns outside -16 .. -12
  true-peak   true peak above -1 dBTP can clip after the platform re-encodes the audio
  lra         loudness range too wide (> 14 LU): quiet parts get lost on a phone speaker
  silence     a stretch of near-silence (< -50 dB) longer than 1.5 s in the final mix
  music-level music should sit well under the voice (about 14-25 dB lower in average level); too loud hurts understanding
"""
import json, os, re, subprocess, sys

TARGET, TOL = -14.0, 2.0
LIM = dict(tp=-1.0, lra=14.0, sil_db=-50, sil_s=1.5, music_min=10.0, music_max=30.0)


def ff(args):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', *args], capture_output=True, text=True)
    return p.stderr


def loudness(path):
    err = ff(['-i', path, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'])
    tail = err[err.rfind('Summary:'):] if 'Summary:' in err else ''
    def num(pat):
        m = re.search(pat, tail)
        return float(m.group(1)) if m else None
    return dict(lufs=num(r'I:\s+(-?[\d.]+)\s+LUFS'), lra=num(r'LRA:\s+(-?[\d.]+)\s+LU'), true_peak=num(r'Peak:\s+(-?[\d.]+)\s+dBFS'))


def silences(path):
    err = ff(['-i', path, '-vn', '-af', 'silencedetect=noise=%ddB:d=%s' % (LIM['sil_db'], LIM['sil_s']), '-f', 'null', '-'])
    starts = [float(x) for x in re.findall(r'silence_start:\s*(-?[\d.]+)', err)]
    durs = [float(x) for x in re.findall(r'silence_duration:\s*([\d.]+)', err)]
    return list(zip(starts, durs))


def mean_db(path):
    err = ff(['-i', path, '-vn', '-af', 'volumedetect', '-f', 'null', '-'])
    m = re.search(r'mean_volume:\s*(-?[\d.]+)\s*dB', err)
    return float(m.group(1)) if m else None


def main(video, ep=None):
    if not os.path.isfile(video): print('audio qa: file not found:', video); return
    out = []

    def add(rule, sev, msg): out.append({'rule': rule, 'severity': sev, 'msg': msg})

    L = loudness(video)
    if L['lufs'] is None: print('audio qa: could not measure loudness'); return
    if abs(L['lufs'] - TARGET) > TOL: add('loudness', 'warn', 'بلندی صدا %.1f LUFS است؛ هدف حدود %d است (بازه‌ی خوب: %d تا %d).' % (L['lufs'], TARGET, TARGET - TOL, TARGET + TOL))
    if L['true_peak'] is not None and L['true_peak'] > LIM['tp']: add('true-peak', 'warn', 'اوج صدا %.1f dBTP است و ممکن است بعد از فشرده‌سازی پلتفرم کلیپ شود (باید زیر %.0f باشد).' % (L['true_peak'], LIM['tp']))
    if L['lra'] is not None and L['lra'] > LIM['lra']: add('lra', 'info', 'دامنه‌ی بلندی صدا %.1f LU است؛ زیاد است و بخش‌های آرام روی بلندگوی گوشی گم می‌شوند.' % L['lra'])
    sil = silences(video)
    if sil: add('silence', 'warn', '%d بازه‌ی سکوت بیشتر از %.1f ثانیه در صدای نهایی هست؛ اولین: از ثانیه‌ی %.1f (%.1f ثانیه).' % (len(sil), LIM['sil_s'], sil[0][0], sil[0][1]))
    gap = None
    if ep:
        v, m = f'episodes/{ep}/voice.mp3', f'episodes/{ep}/music.wav'
        if os.path.isfile(v) and os.path.isfile(m):
            dv, dm = mean_db(v), mean_db(m)
            if dv is not None and dm is not None:
                gap = round(dv - dm, 1)
                if gap < LIM['music_min']: add('music-level', 'warn', 'موزیک فقط %.1f dB از صدای راوی آرام‌تر است؛ زیاد بلند است و روی شفافیت حرف اثر می‌گذارد.' % gap)
                elif gap > LIM['music_max']: add('music-level', 'info', 'موزیک %.1f dB از صدای راوی آرام‌تر است؛ تقریباً شنیده نمی‌شود.' % gap)
    stats = dict(video=os.path.basename(video), lufs=L['lufs'], true_peak=L['true_peak'], lra=L['lra'], silences=len(sil), voice_minus_music_db=gap)
    dest = f'episodes/{ep}/audio_qa.json' if ep and os.path.isdir(f'episodes/{ep}') else os.path.splitext(video)[0] + '.audio_qa.json'
    json.dump({'stats': stats, 'findings': out}, open(dest, 'w', encoding='utf8'), ensure_ascii=False, indent=1)
    print('AUDIO QA %s: %.1f LUFS، اوج %s dBTP، دامنه %s LU، سکوت‌ها: %d | هشدار: %d' % (stats['video'], L['lufs'], L['true_peak'], L['lra'], len(sil), sum(1 for o in out if o['severity'] == 'warn')))
    for o in out: print(' -', '⚠' if o['severity'] == 'warn' else 'ℹ', o['msg'])


if __name__ == '__main__':
    try: main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    except Exception as e: print('audio qa skipped:', e)   # a check must never break a build
