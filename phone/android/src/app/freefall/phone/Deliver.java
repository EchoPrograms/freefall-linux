package app.freefall.phone;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

/** While something waits for the laptop: looks for it now and then, also with the app closed, and hands it over. */
public class Deliver extends JobService {
    private static final int JOB = 1;
    private static final long EVERY = 15 * 60000, MOST = 8 * 60000, UNREACHED = 60000;
    private final Handler main = new Handler(Looper.getMainLooper());
    private Runnable watch;

    static void plan(Context c, boolean wanted) {
        JobScheduler jobs = c.getSystemService(JobScheduler.class);
        if (!wanted) jobs.cancel(JOB);
        else if (jobs.getPendingJob(JOB) == null) // scheduling again would start the period anew
            jobs.schedule(new JobInfo.Builder(JOB, new ComponentName(c, Deliver.class)).setPeriodic(EVERY)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build());
    }

    @Override public boolean onStartJob(JobParameters job) {
        Session session = Session.get(this);
        // an open app does it itself
        if (!session.deliver()) return false;
        long start = SystemClock.elapsedRealtime();
        watch = new Runnable() {
            @Override public void run() {
                long ran = SystemClock.elapsedRealtime() - start;
                if (ran < MOST && session.delivering(ran > UNREACHED)) main.postDelayed(this, 1000);
                else {
                    end(session);
                    jobFinished(job, false);
                    session.plan(); // cancels when nothing waits any more
                }
            }
        };
        main.postDelayed(watch, 1000);
        return true;
    }

    private void end(Session session) {
        main.removeCallbacks(watch);
        session.delivered();
    }

    @Override public boolean onStopJob(JobParameters job) {
        end(Session.get(this));
        return false; // the next period tries again
    }
}
