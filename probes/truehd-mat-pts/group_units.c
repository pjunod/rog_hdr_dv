// Repack an audio track's packets G at a time into one Matroska block each,
// the way some muxers store several TrueHD access units per block. Video
// packets are copied unchanged. Usage: group_units IN OUT.mkv G
#include <libavformat/avformat.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    int group = atoi(argv[3]);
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
    AVPacket *pkt = av_packet_alloc(), *block = av_packet_alloc();
    int n = 0;
    while (av_read_frame(in, pkt) >= 0) {
        AVStream *ist = in->streams[pkt->stream_index];
        AVStream *ost = out->streams[pkt->stream_index];
        if (ist->codecpar->codec_type != AVMEDIA_TYPE_AUDIO) {
            av_packet_rescale_ts(pkt, ist->time_base, ost->time_base);
            av_interleaved_write_frame(out, pkt);
            continue;
        }
        if (n == 0) {
            av_packet_ref(block, pkt);
        } else {
            int old = block->size;
            av_grow_packet(block, pkt->size);
            memcpy(block->data + old, pkt->data, pkt->size);
            block->duration += pkt->duration;
        }
        av_packet_unref(pkt);
        if (++n == group) {
            av_packet_rescale_ts(block, ist->time_base, ost->time_base);
            av_interleaved_write_frame(out, block);
            n = 0;
        }
    }
    av_write_trailer(out);
    avio_closep(&out->pb);
    return 0;
}
