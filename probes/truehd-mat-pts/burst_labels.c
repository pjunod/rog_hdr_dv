// Feed packets one by one to the spdif muxer (as mpv's ad_spdif does) and
// report, for each emitted burst, the pts of the packet whose write returned
// it and of the burst's first unit: the first packet written, then the packet
// that returned the previous burst (spdifenc returns a TrueHD MAT frame while
// writing the unit that starts the next one).
#include <libavformat/avformat.h>
#include <stdio.h>
static int written;
static int wcb(void *o, const uint8_t *b, int n){ written += n; return n; }
int main(int argc,char**argv){
  AVFormatContext *in=NULL; if(avformat_open_input(&in,argv[1],NULL,NULL)<0) return 1;
  avformat_find_stream_info(in,NULL);
  int si=av_find_best_stream(in,AVMEDIA_TYPE_AUDIO,-1,-1,NULL,0); AVStream *ist=in->streams[si];
  AVFormatContext *o=NULL; avformat_alloc_output_context2(&o,NULL,"spdif",NULL);
  unsigned char *buf=av_malloc(4096); o->pb=avio_alloc_context(buf,4096,1,NULL,NULL,wcb,NULL);
  AVStream *os=avformat_new_stream(o,NULL); avcodec_parameters_copy(os->codecpar,ist->codecpar);
  if(avformat_write_header(o,NULL)<0) return 2; avio_flush(o->pb); written=0;
  AVPacket *p=av_packet_alloc(); double first=-1; int n=0,bursts=0,since=0;
  while(av_read_frame(in,p)>=0 && bursts<8){
    if(p->stream_index!=si){av_packet_unref(p);continue;}
    double pts=p->pts*av_q2d(ist->time_base); if(first<0) first=pts; since++;
    p->pts=p->dts=0; p->stream_index=0; written=0;
    av_write_frame(o,p); avio_flush(o->pb); n++;
    if(written){ printf("burst %d: %d bytes, trigger pkt #%d pts=%.4f, first unit pts=%.4f, units in burst=%d, label error=%.4f s\n",bursts,written,n,pts,first,since-1,pts-first); bursts++; first=pts; since=1; }
    av_packet_unref(p);
  }
  return 0;
}
