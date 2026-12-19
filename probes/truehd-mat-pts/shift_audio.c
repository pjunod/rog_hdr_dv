// Add BY seconds to every audio packet timestamp from AT seconds on, leaving
// the TrueHD input_timing inside the packets continuous, as an edited or
// joined file can. Usage: shift_audio IN OUT.mkv AT BY
#include <libavformat/avformat.h>
#include <math.h>
#include <stdlib.h>

int main(int argc, char **argv)
{
    if (argc != 5)
        return 2;
    double at = atof(argv[3]), by = atof(argv[4]);
    AVFormatContext *in = NULL, *out = NULL;
    if (avformat_open_input(&in, argv[1], NULL, NULL) < 0 ||
        avformat_find_stream_info(in, NULL) < 0)
        return 1;
    avformat_alloc_output_context2(&out, NULL, "matroska", argv[2]);
    for (unsigned i = 0; i < in->nb_streams; i++) {
        AVStream *st = avformat_new_stream(out, NULL);
        avcodec_parameters_copy(st->codecpar, in->streams[i]->codecpar);
        st->codecpar->codec_tag = 0;
        st->time_base = in->streams[i]->time_base;
    }
    if (avio_open(&out->pb, argv[2], AVIO_FLAG_WRITE) < 0 ||
        avformat_write_header(out, NULL) < 0)
        return 3;
    AVPacket *pkt = av_packet_alloc();
    while (av_read_frame(in, pkt) >= 0) {
        AVStream *ist = in->streams[pkt->stream_index];
        AVStream *ost = out->streams[pkt->stream_index];
        if (ist->codecpar->codec_type == AVMEDIA_TYPE_AUDIO &&
            pkt->pts * av_q2d(ist->time_base) >= at) {
            int64_t d = llround(by / av_q2d(ist->time_base));
            pkt->pts += d;
            pkt->dts += d;
        }
        av_packet_rescale_ts(pkt, ist->time_base, ost->time_base);
        av_interleaved_write_frame(out, pkt);
    }
    av_write_trailer(out);
    avio_closep(&out->pb);
    return 0;
}
